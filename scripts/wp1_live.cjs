// Isolated live HTTP acceptance. Run after building frontend, with Chrome installed.
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { randomUUID } = require("node:crypto");
const { once } = require("node:events");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("node:module").createRequire(
  path.resolve(__dirname, "../frontend/package.json"),
)("playwright");

const root = path.resolve(__dirname, "..");
const frontend = path.join(root, "frontend");
const base = "http://127.0.0.1:3210";
const api = "http://127.0.0.1:18000";
const env = {
  ...process.env,
  CSGUARD_ROOT: root,
  LINE_ADMIN_KEY: randomUUID(),
  LINE_STATE_DIR: fs.mkdtempSync(path.join(require("os").tmpdir(), "f14-test-")),
  CSGUARD_API_KEY: randomUUID(),
  CSGUARD_TESTING: "1",
  CSGUARD_JUDGE_MODE: "rule",
  CSGUARD_RETRIEVAL: "all",
  DATABASE_URL: "memory",
  AGENT_BASE_URL: "",
  LLM_API_KEY: "",
  LLM_PROVIDER: "mock",
  PYTHONUTF8: "1",
};
const children = [];
function start(cmd, args, cwd, settings, stream, ready) {
  const child = spawn(cmd, args, { cwd, env: settings, windowsHide: true });
  children.push(child);
  return new Promise((resolve, reject) => {
    child.once("error", reject);
    child.once("exit", () =>
      reject(Error("Service stopped. Check dependencies and ports.")),
    );
    let output = "";
    child[stream].setEncoding("utf8").on("data", (chunk) => {
      output += chunk;
      const match = output.match(ready);
      if (match) resolve(match[1]);
    });
    setTimeout(() => reject(Error("Service startup timeout")), 20000).unref();
  });
}

async function verify(browser, password) {
  const page = await browser.newPage({
    httpCredentials: { username: "D", password },
  });
  page.setDefaultTimeout(10000);
  const button = (name) => page.getByRole("button", { name, exact: true });
  const row = (id) =>
    page.locator(".item").filter({ has: page.getByText(id, { exact: true }) });
  const response = (suffix, method) =>
    page.waitForResponse(
      (r) =>
        r.url() === base + "/api" + suffix && r.request().method() === method,
    );
  const errors = [];
  page.on("pageerror", (err) => errors.push(err.name));
  assert.equal((await fetch(base + "/api/config")).status, 401);
  await page.goto(base);
  const config = await page.request.get(base + "/api/config");
  assert.equal((await config.json()).live, true);
  assert.ok(!(await config.text()).includes(env.CSGUARD_API_KEY));
  const original = await (
    await page.request.get(base + "/api/scenarios/SC-001")
  ).json();
  assert.equal(original.id, "SC-001");
  await row(original.id).getByText("複製").click();
  const created = response("/scenarios", "POST");
  await button("儲存").click();
  const saved = await created;
  assert.equal(saved.status(), 201);
  const copy = await saved.json();
  assert.ok(copy.id && copy.id !== original.id);
  assert.deepEqual(copy, {
    ...original,
    id: copy.id,
    title: original.title + " 副本",
  });
  const download = page.waitForEvent("download");
  await row(copy.id).getByText("下載 JSON").click();
  const file = await download;
  assert.equal(file.suggestedFilename(), copy.id + ".json");
  assert.deepEqual(
    JSON.parse(fs.readFileSync(await file.path(), "utf8")),
    copy,
  );
  assert.deepEqual(
    await (await page.request.get(base + "/api/scenarios/SC-001")).json(),
    original,
  );
  console.log("PASS: F1 copy, full JSON download, original unchanged");

  const copyUrl = base + "/api/scenarios/" + copy.id;
  const headers = { Origin: base, "If-Match": saved.headers().etag };
  const updated = { ...copy, title: "WP1 ETag" };
  const put = (data, headers) => page.request.put(copyUrl, { data, headers });
  assert.equal((await put(updated, { Origin: base })).status(), 428);
  assert.equal(
    (
      await put(updated, { ...headers, Origin: "https://example.invalid" })
    ).status(),
    403,
  );
  assert.equal((await put(updated, headers)).status(), 200);
  assert.equal((await put(copy, headers)).status(), 412);
  assert.deepEqual(await (await page.request.get(copyUrl)).json(), updated);
  console.log("PASS: origin, missing and stale If-Match");

  await row(original.id).getByRole("checkbox").check();
  await button("設定測試（1）").click();
  await page.getByText(/選擇缺陷 D1/).click();
  await page
    .locator("label")
    .filter({ has: page.getByText("D1", { exact: true }) })
    .getByRole("checkbox")
    .check();
  const accepted = response("/runs?background=true", "POST");
  const result = page.waitForResponse(
    (r) =>
      r.url().startsWith(base + "/api/runs/") && r.url().endsWith("/report"),
    { timeout: 30000 },
  );
  const before = Date.now();
  await button("送出測試（使用額度）").click();
  const [job, reportResponse] = await Promise.all([accepted, result]);
  assert.equal(job.status(), 202);
  const id = (await job.json()).run_id;
  const url = "/runs/" + id;
  const report = await reportResponse.json();
  assert.equal(report.run_id, id);
  assert.equal(report.cases[0].verdict.category, "R2");
  const detail = page.getByRole("button", { name: /查看回合/ }).first();
  await detail.waitFor();
  const elapsed = Date.now() - before;
  assert.ok(elapsed < 30000);
  console.log("PASS: F6 browser to report (rule), ms:", elapsed);
  await page.reload();
  await button("歷史紀錄").click();
  await row(id).getByText("查看報告").click();
  const turn = response("/turns/" + report.cases[0].turn.turn_id, "GET");
  await detail.click();
  const snapshot = await (await turn).json();
  assert.equal(snapshot.turn.run_id, id);
  await page.getByText(/考官模型與提示版本.*規則考官.*rule-baseline/).waitFor();
  await page.getByText("條文來源：全部 36 條", { exact: true }).first().waitFor();
  assert.equal(await page.getByText(/^檢索編號/).count(), 0);
  assert.ok(snapshot.context.order);
  assert.ok(snapshot.verdict.citations.length > 0);
  assert.deepEqual(
    snapshot.verdict.citations,
    report.cases[0].verdict.citations,
  );
  const stats = page.getByRole("region", { name: "覆核校準" });
  async function checkStats(n, agreement, kappa) {
    await stats.getByText(agreement, { exact: true }).first().waitFor();
    assert.deepEqual(await stats.locator("dd").allTextContents(), [n, agreement, kappa]);
  }
  await checkStats("0", "無資料", "無資料");
  const review = page.locator("article fieldset").first();
  await review.getByText("同意", { exact: true }).click();
  await review.getByText("儲存覆核").click();
  await review.getByText(/已儲存 · 同意 · R2/).waitFor();
  await checkStats("1", "100%", "1.00");
  await review.getByText("推翻", { exact: true }).click();
  await review.getByLabel("改判分類").selectOption("N");
  await review.getByText("更新覆核").click();
  await review.getByText(/已儲存 · 推翻 · N/).waitFor();
  const records = await (
    await page.request.get(base + "/api" + url + "/annotations")
  ).json();
  assert.equal(records.total, 1);
  assert.equal(records.items[0].category, "N");
  const metrics = await (await fetch(api + url + "/calibration")).json();
  assert.equal(metrics.n, 1);
  assert.equal(metrics.agreement, 0);
  await checkStats("1", "0%", "0.00");
  assert.deepEqual(errors, []);
  console.log("PASS: history, review update, backend calibration");

  await page.route("**/api" + url + "/calibration", (route) =>
    route.fulfill({ json: {} }), { times: 1 });
  // Same number of clauses, different mode. Do not infer the source from length.
  await page.route("**/api" + url + "/report", (route) => route.fulfill({
    json: { ...report, judge_models: ["gemini-3.6-flash"], judge_version: "llm-judge-v1+abc12345" },
  }));
  await page.route("**/api/turns/" + snapshot.turn.turn_id, (route) => route.fulfill({
    json: { ...snapshot, retrieval_mode: "keyword" },
  }));
  await page.reload();
  await button("歷史紀錄").click();
  await row(id).getByText("查看報告").click();
  await stats.getByRole("button", { name: "重新讀取校準" }).click();
  await checkStats("1", "0%", "0.00");
  await page.getByText(/Gemini 3\.6 Flash.*llm-judge-v1\+abc12345/).waitFor();
  await detail.click();
  await page.getByText("檢索編號 " + snapshot.retrieved.join("、"), { exact: true }).waitFor();
  console.log("PASS: judge model, prompt version, all and keyword retrieval");

  assert.ok(!(await config.text()).includes(env.LINE_ADMIN_KEY));
  await button("LINE 即時對話").click();
  await page.getByText("尚無對話紀錄").waitFor();
  page.once("dialog", dialog => dialog.accept());
  const changed = response("/line/settings", "POST");
  await button("D9 免運門檻").click();
  assert.equal((await (await changed).json()).defect, "D9");
  require("node:child_process").execFileSync(process.env.PYTHON || "python", ["-c", `
import os,sys
from pathlib import Path
sys.path.insert(0,"backend")
from app.core.line_review import LineReview,Exchange
store=LineReview(Path(os.environ["LINE_STATE_DIR"])/"line-review.sqlite")
store.record("LINE-demo",store.state(),Exchange("滿多少免運","單筆訂單滿 NT$800 免運","2027-01-15T10:00:00+08:00",False))
store.switch("D1")
store.record("LINE-date",store.state(),Exchange("ORD-1023 最後以哪一天為準？","ORD-1023 預計 2027-03-10 出貨","2027-01-15T10:01:00+08:00",False))
`], {cwd:root,env});
  await page.getByText("R7 · 未通過", { exact: true }).waitFor();
  await page.getByText("R7 · 未通過（次要 R2）", { exact: true }).waitFor();
  await page.getByText(/FREE-1.1/).first().waitFor();
  await page.setViewportSize({width:375,height:780});
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= 375));
  assert.deepEqual(errors, []);
  console.log("PASS: F14 admin switch, background refresh, R7 evidence and mobile layout");
}

async function run() {
  assert.ok(
    fs.existsSync(path.join(frontend, "dist/index.html")),
    "Build frontend first",
  );
  await start(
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
    root,
    env,
    "stderr",
    /Uvicorn running/,
  );
  const password = await start(
    process.execPath,
    ["server.mjs"],
    frontend,
    { ...env, MODE: "live", ROLE: "admin", REVIEWER_ID: "wp1" },
    "stdout",
    /單次啟動密碼 ([a-f0-9]{36})/,
  );
  const browser = await chromium.launch({ channel: "chrome" });
  try {
    await verify(browser, password);
  } finally {
    await browser.close();
  }
}
run()
  .catch((err) => {
    console.error(err);
    process.exitCode = 1;
  })
  .finally(async () => {
    await Promise.all(
      children
        .filter((c) => c.pid && c.exitCode === null)
        .map((c) => {
          const done = once(c, "exit");
          c.kill();
          return done;
        }),
    );
    fs.rmSync(env.LINE_STATE_DIR, { recursive: true, force: true });
  });
