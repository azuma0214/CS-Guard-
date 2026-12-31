import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { once } from "node:events";
import assert from "node:assert/strict";
const seen = [];
let lastReview;
const mock = createServer((req, res) => {
  seen.push([req.url, req.headers["x-api-key"]]);
  if(req.url.startsWith("/line/"))return res.writeHead(200).end(JSON.stringify({admin:req.headers["x-line-admin-key"]==="fake-admin"}));
  assert.equal(req.headers["x-line-admin-key"],undefined);
  if (req.method === "PUT" && req.headers["if-match"] === '"old"')
    return res.writeHead(412).end('{"detail":"stale"}');
  if (req.url === "/annotations" && req.method === "POST") {
    let body = "";
    req.on("data", chunk => body += chunk);
    req.on("end", () => {
      lastReview = JSON.parse(body);
      res.writeHead(200).end('{"ok":true}');
    });
    return;
  }
  if (req.method === "POST")
    return res
      .writeHead(202, { Location: "/runs/test" })
      .end('{"run_id":"test"}');
  res.writeHead(200, { ETag: '"new"', "Cache-Control": "no-store" }).end("{}");
});
mock.listen(18000, "127.0.0.1");
await once(mock, "listening");
const base = "http://127.0.0.1:3210";
async function test(MODE, ROLE, REVIEWER_ID = "d1") {
  const child = spawn(process.execPath, ["server.mjs"], {
    env: {
      ...process.env,
      MODE,
      LINE_ADMIN_KEY:"fake-admin",
      ROLE,
      REVIEWER_ID,
      PUBLIC_RUN_IDS: "ok",
      CSGUARD_API_KEY: "fake-test",
    },
  });
  try {
    const pass = await new Promise((yes, no) => {
      child.once("exit", () => no(Error("port busy")));
      child.stdout.once("data", (d) =>
        yes(d.toString().trim().split(" ").pop()),
      );
    });
    const headers = {
      "Content-Type": "application/json",
      origin: base,
      "X-API-Key": "ignored",
    };
    const call = (path, method = "GET", payload) =>
      fetch(base + "/api" + path, {
        headers,
        method,
        body: JSON.stringify(payload),
      });
    const post = (scenario_ids = ["SC-001"]) =>
      call("/runs?background=true", "POST", { scenario_ids });
    const mark = (category = "R2", turn_id = "T-1") =>
      call("/annotations", "POST", { turn_id, category, note: "確認", annotator: "spoof" });
    const stats = "/runs/ok/calibration";
    if (MODE === "public") {
      assert.equal((await call(stats)).status, 403);
      assert.equal((await call("/line/reviews")).status,403);
      assert.equal((await mark()).status, 403);
      assert.equal((await post()).status, 403);
      assert.equal((await call("/turns/T-1")).status, 403);
      assert.equal((await call("/runs")).status, 403);
      assert.equal((await call("/runs/no/report")).status, 403);
      assert.equal((await call("/runs/ok/report")).status, 200);
      assert.equal(seen.at(-1)[1], undefined);
      return;
    }
    assert.equal((await call("/runs")).status, 401);
    assert.equal((await call(stats)).status, 401);
    headers.Authorization =
      "Basic " + Buffer.from("D:" + pass).toString("base64");
    headers["X-Line-Admin-Key"]="fake-admin";
    const canReview = ROLE === "admin" || ROLE === "reviewer";
    assert.equal((await call(stats)).status, canReview ? 200 : 403);
    if (canReview) {
      assert.deepEqual(seen.at(-1), [stats, "fake-test"]);
      assert.equal((await call(stats, "POST", {})).status, 404);
      assert.equal((await call(stats + "?limit=1")).status, 400);
      assert.equal((await call("/runs/EV-01/calibration")).status, 422);
    }
    assert.equal((await (await call("/line/reviews")).json()).admin, ROLE==="admin");
    assert.equal((await call("/line/settings","POST",{defect:"D9"})).status,ROLE==="admin"?200:403);
    if (!REVIEWER_ID || ROLE === "viewer" || ROLE === "editor") {
      assert.equal((await mark()).status, 403);
      if (ROLE !== "viewer") return;
    } else {
      for (const category of ["R2", "N"]) {
        assert.equal((await mark(category)).status, 200);
        assert.deepEqual(seen.at(-1), ["/annotations", "fake-test"]);
        assert.deepEqual(lastReview, { turn_id: "T-1", category, note: "確認", annotator: "review:d1" });
      }
      assert.equal((await mark("R11")).status, 422);
      assert.equal((await mark("N", "T-DEMO-001")).status, 422);
      assert.equal((await mark("N", "T-R-1-EV-01")).status, 422);
      headers.origin = "https://example.invalid";
      assert.equal((await mark()).status, 403);
      headers.origin = base;
      if (ROLE === "reviewer") {
        assert.equal((await post()).status, 403);
        return;
      }
    }
    if (ROLE === "viewer") {
      assert.equal((await post()).status, 403);
      assert.equal((await call("/turns/T-1")).status, 403);
      assert.equal((await call("/runs/test/annotations")).status, 403);
      return;
    }
    assert.equal((await call("/turns/T-1")).status, 200);
    headers.origin = "https://example.invalid";
    assert.equal((await post()).status, 403);
    headers.origin = base;
    assert.equal((await post([])).status, 422);
    const r = await post();
    assert.equal(r.status, 202);
    assert.equal(r.headers.get("location"), "/runs/test");
    assert.deepEqual(seen.at(-1), ["/runs?background=true", "fake-test"]);
    for (const path of [
      "/runs?offset=0&limit=2&status=done",
      "/runs/test/annotations",
      "/turns/T-1",
    ]) {
      assert.equal((await call(path)).status, 200);
      assert.deepEqual(seen.at(-1), [path, "fake-test"]);
    }
    assert.equal(
      (await call("/scenarios/SC-001")).headers.get("etag"),
      '"new"',
    );
    assert.equal(seen.at(-1)[1], undefined);
    headers["If-Match"] = '"old"';
    assert.equal((await call("/scenarios/SC-001", "PUT", {})).status, 412);
  } finally {
    child.kill();
    if (child.exitCode === null && !child.signalCode) await once(child, "exit");
  }
}
try {
  await test("live", "admin");
  await test("live", "viewer");
  await test("live", "editor");
  await test("live", "reviewer");
  await test("live", "reviewer", "");
  await test("public", "viewer");
  console.log("Proxy PASS");
} finally {
  mock.close();
}
