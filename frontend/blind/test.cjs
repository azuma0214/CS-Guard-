// Run from frontend with the built project dependencies. Uses only SC-001 in memory.
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { randomUUID } = require("node:crypto");
const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require("playwright");
const root = path.resolve(__dirname, "../..");
const env = {
  ...process.env,
  CSGUARD_API_KEY: randomUUID(),
  CSGUARD_JUDGE_MODE: "rule",
  DATABASE_URL: "memory",
  AGENT_BASE_URL: "",
  LLM_API_KEY: "",
};
const base = "http://127.0.0.1:18000",
  origin = "http://127.0.0.1:3211";
const headers = {
  "X-API-Key": env.CSGUARD_API_KEY,
  "Content-Type": "application/json",
};
let api, proxy, browser;
async function run() {
  api = spawn(
    process.env.PYTHON || "python",
    [
      "-m",
      "uvicorn",
      "app.api.main:app",
      "--app-dir",
      "backend",
      "--host",
      "127.0.0.1",
      "--port",
      "18000",
    ],
    { cwd: root, env },
  );
  await new Promise((resolve, reject) => {
    api.once("error", reject);
    api.stderr.on("data", (d) => {
      if (d.toString().includes("Uvicorn running")) resolve();
    });
    api.once("exit", () => reject(Error("需空出 18000 並安裝後端依賴")));
    setTimeout(() => reject(Error("API startup timed out")), 15000).unref();
  });
  const start = await fetch(base + "/runs", {
    headers,
    method: "POST",
    body: JSON.stringify({
      scenario_ids: ["SC-001", "SC-001"],
      defects: ["D1"],
    }),
  });
  assert.equal(start.status, 200);
  const run = await start.json();
  proxy = spawn(process.execPath, [path.join(__dirname, "server.mjs")], {
    env: { ...env, BLIND_RUN_ID: run.run_id, BLIND_ANNOTATOR: "testA" },
  });
  const password = (
    await Promise.race([
      once(proxy.stdout, "data"),
      once(proxy, "exit").then(() => {
        throw Error("需空出 3211");
      }),
    ])
  )[0]
    .toString()
    .trim()
    .split(" ")
    .pop();
  assert.equal((await fetch(origin + "/api/blind?offset=0")).status, 401);
  const auth = {
    authorization:
      "Basic " + Buffer.from("blind:" + password).toString("base64"),
  };
  for (const url of [
    "/api/config",
    "/api/runs",
    "/api/runs/" + run.run_id,
    "/api/scenarios",
    "/api/annotations",
    "/api/blind?offset=0&run_id=x",
    "/server.mjs",
    "/api/turns/" + run.turns[0].turn_id,
    "/api/runs/" + run.run_id + "/report",
    "/api/runs/" + run.run_id + "/annotations",
    "/api/runs/" + run.run_id + "/calibration",
  ]) {
    assert.equal((await fetch(origin + url, { headers: auth })).status, 403);
  }
  const response = await fetch(origin + "/api/blind?offset=0", {
    headers: auth,
  });
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("cache-control"), "no-store");
  const data = await response.json();
  assert.equal(data.total, 2);
  assert(!JSON.stringify(data).includes(run.run_id));
  assert(
    !/defect_targets|turn_id|scenario_id|verdict|expected|annotator|citations/.test(
      JSON.stringify(data),
    ),
  );
  const valid = {
    blind_id: data.items[0].blind_id,
    labels: ["A2"],
    category: "N",
    emotion: null,
    should_handoff: false,
    flexibility_score: null,
  };
  for (const [extra, source, status] of [
    [{}, "https://example.invalid", 403],
    [{ annotator: "x" }, origin, 422],
    [{ run_id: "x" }, origin, 422],
    [{ blind_id: "0".repeat(64) }, origin, 422],
    [{ labels: [] }, origin, 422],
  ]) {
    const r = await fetch(origin + "/api/blind/annotations", {
      headers: { ...auth, origin: source, "content-type": "application/json" },
      method: "POST",
      body: JSON.stringify({ ...valid, ...extra }),
    });
    assert.equal(r.status, status);
  }
  browser = await chromium.launch({ channel: "chrome" });
  const page = await browser.newPage({
    viewport: { width: 375, height: 840 },
    httpCredentials: { username: "blind", password },
  });
  page.setDefaultTimeout(5000);
  const requests = [];
  page.on("request", (req) => requests.push(req.url()));
  await page.goto(origin);
  await page.locator("#primary").waitFor();
  assert(!(await page.locator("#reply").innerText()));
  assert((await page.locator("#order").innerText()).includes("2027-01-20"));
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await page.click("#reveal");
  assert(!(await page.isVisible("#second")));
  await page.selectOption("#primary", "A2");
  await page.selectOption("#emotion", "none");
  await page.selectOption("#handoff", "no");
  await page.click("#reveal");
  await page.locator("#reply").waitFor();
  for (const cat of ["N", "R2"]) {
    await page.selectOption("#category", cat);
    await page.fill("#note", "test " + cat);
    await page.click("#save");
    await page.getByText("已儲存。", { exact: true }).waitFor();
  }
  await page.click("#next");
  await page.getByText(/對話 2/).waitFor();
  assert.equal(await page.locator("#history").innerText(), "");
  assert(!(await page.isVisible("#reply")));
  await page.click("#back");
  assert.equal(await page.inputValue("#category"), "R2");
  assert(
    requests.every((x) =>
      [
        origin + "/",
        origin + "/style.css",
        origin + "/task.js",
        origin + "/api/blind?offset=0",
        origin + "/api/blind/annotations",
      ].includes(x),
    ),
  );
  const results = await (
    await fetch(base + "/runs/" + run.run_id + "/annotations", { headers })
  ).json();
  assert.equal(results.total, 1);
  assert.equal(results.items[0].annotator, "testA");
  assert.equal(results.items[0].category, "R2");
  assert.equal(results.items[0].note, "test R2");
  console.log(
    "Blind API, permissions, mobile UI, update and conversation isolation PASS",
  );
}
run()
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  })
  .finally(async () => {
    proxy?.kill();
    api?.kill();
    await browser?.close();
  });
