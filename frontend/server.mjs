import express from "express";
import { randomBytes } from "node:crypto";
import { existsSync } from "node:fs";
import { fixtures } from "./demo.mjs";
if (existsSync(".env")) process.loadEnvFile(".env");
const app = express(),
  host = "127.0.0.1:3210",
  env = process.env,
  mode = env.MODE || "demo",
  key = env.CSGUARD_API_KEY,
  password = randomBytes(18).toString("hex");
const live = mode === "live",
  pub = mode === "public",
  role = env.ROLE || "viewer",
  approved = (env.PUBLIC_RUN_IDS || "")
    .split(",")
    .filter((x) => /^[\w-]+$/.test(x));
if (
  !["live", "demo", "public"].includes(mode) ||
  !["viewer", "editor", "reviewer", "admin"].includes(role)
)
  throw Error("Invalid mode or role");
const write = live && !!key && ["editor", "admin"].includes(role),
  review = live && !!key && ["reviewer", "admin"].includes(role);
const lineAdmin = live && !!key && role === "admin" && !!env.LINE_ADMIN_KEY && env.LINE_ADMIN_KEY !== key;
const reviewer = review && env.REVIEWER_ID?.trim()
  ? "review:" + env.REVIEWER_ID.trim()
  : null;
app.disable("etag");
app.disable("x-powered-by");
app.use((req, res, next) => {
  if (req.headers.host !== host) return res.sendStatus(403);
  res.set({
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
  });
  if (
    live &&
    req.headers.authorization !==
      "Basic " + Buffer.from("D:" + password).toString("base64")
  )
    return res
      .set("WWW-Authenticate", 'Basic realm="CS-Guard"')
      .sendStatus(401);
  if (
    req.method !== "GET" &&
    (req.headers.origin !== "http://" + host || !req.is("application/json"))
  )
    return res.sendStatus(403);
  next();
});
app.use(express.static("dist"));
app.get("/api/config", (req, res) =>
  res.json({
    live: mode !== "demo",
    pub,
    approved: pub ? approved : [],
    write,
    review,
    reviewer,
    lineAdmin,
    internal: live && !!key,
    fixtures: mode === "demo" ? fixtures : undefined,
  }),
);
app.use("/api", express.json({ limit: "1mb" }), async (req, res) => {
  const path = req.path,
    method = req.method,
    writing = method !== "GET";
  if (mode === "demo") return res.sendStatus(403);
  const report = path.match(/^\/runs\/([\w-]+)\/report$/);
  if (pub && (writing || !report || !approved.includes(report[1])))
    return res.sendStatus(403);
  const history = path === "/runs" && !writing,
    calibration = /^\/runs\/[\w-]+\/calibration$/.test(path),
    ann = /^\/runs\/[\w-]+\/annotations$/.test(path),
    turn = /^\/turns\/[\w-]+$/.test(path);
  const marking = method === "POST" && path === "/annotations";
  const lineRead = method === "GET" && path === "/line/reviews";
  const lineWrite = method === "POST" && path === "/line/settings";
  if ((lineRead && (!live || !key)) || (lineWrite && !lineAdmin))
    return res.sendStatus(403);
  const allowed =
    method === "GET"
      ? lineRead || history ||
        calibration ||
        ann ||
        turn ||
        report ||
        /^\/(health|scenarios(\/SC-[\w-]+)?|runs\/[\w-]+)$/.test(path)
      : method === "POST"
        ? lineWrite || marking || path === "/scenarios" || req.url === "/runs?background=true"
        : method === "PUT" && /^\/scenarios\/SC-[\w-]+$/.test(path);
  if (!allowed) return res.sendStatus(404);
  if (
    (writing && !(marking ? reviewer : write)) ||
    ((calibration || ann || turn) && !review) ||
    ((turn || history) && !key)
  )
    return res.sendStatus(403);
  if (/DEMO-|EV-/i.test(path)) return res.sendStatus(422);
  if (method === "PUT" && !req.headers["if-match"]) return res.sendStatus(428);
  if (
    writing &&
    path === "/runs" &&
    (!Array.isArray(req.body?.scenario_ids) ||
      !req.body.scenario_ids.length ||
      !req.body.scenario_ids.every(
        (x) => typeof x === "string" && /^SC-[\w-]+$/.test(x),
      ))
  )
    return res.sendStatus(422);
  if (marking) {
    const { turn_id, category, note = "" } = req.body ?? {};
    if (
      typeof turn_id !== "string" || !/^T-[\w-]+$/.test(turn_id) ||
      /DEMO-|EV-/i.test(turn_id) ||
      typeof category !== "string" || !/^(N|R[1-9]|R10)$/.test(category) ||
      typeof note !== "string" || note.length > 1000
    ) return res.sendStatus(422);
    req.body = { turn_id, category, note, annotator: reviewer };
  }
  const headers = { Accept: "application/json" };
  if ((lineRead || lineWrite) && lineAdmin) headers["X-Line-Admin-Key"] = env.LINE_ADMIN_KEY;
  if (lineRead || writing || calibration || ann || history || turn) headers["X-API-Key"] = key;
  if (writing) headers["Content-Type"] = "application/json";
  if (method === "PUT") headers["If-Match"] = req.headers["if-match"];
  const target = new URL("http://127.0.0.1:18000" + path);
  for (const [k, v] of Object.entries(req.query)) {
    if (
      typeof v !== "string" ||
      !(
        (history && k === "status") ||
        ((history || ann) && ["offset", "limit"].includes(k)) ||
        (writing && path === "/runs" && k === "background") ||
        (path === "/scenarios" && !writing && k === "tag")
      )
    )
      return res.sendStatus(400);
    target.searchParams.set(k, v);
  }
  try {
    const r = await fetch(target, {
      method,
      headers,
      body: writing ? JSON.stringify(req.body) : undefined,
      redirect: "error",
      signal: AbortSignal.timeout(20000),
    });
    const body = await r.text();
    for (const h of ["ETag", "Location", "Retry-After", "Cache-Control"])
      if (r.headers.has(h)) res.set(h, r.headers.get(h));
    res.status(r.status).type("application/json").send(body);
  } catch {
    res.status(502).json({
      detail: "無法連線至 Docker 18000。請先確認上次結果，避免重送。",
    });
  }
});
app.listen(3210, "127.0.0.1", () =>
  console.log(
    "http://" + host,
    live ? "登入 D，單次啟動密碼 " + password : mode,
  ),
);
