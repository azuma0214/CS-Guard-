import express from "express";
import { randomBytes } from "node:crypto";
import { fileURLToPath } from "node:url";

const {
  CSGUARD_API_KEY: key,
  BLIND_RUN_ID: run,
  BLIND_ANNOTATOR: person,
} = process.env;
if (
  !key?.trim() ||
  !/^R-[a-f0-9]{32}$/.test(run || "") ||
  !/^[a-zA-Z0-9_-]{1,40}$/.test(person || "")
)
  throw Error("請設定 CSGUARD_API_KEY、BLIND_RUN_ID 和 BLIND_ANNOTATOR");
const host = "127.0.0.1:3211",
  app = express();
const password = randomBytes(18).toString("hex");
const auth = "Basic " + Buffer.from("blind:" + password).toString("base64");
const upstream = "http://127.0.0.1:18000/runs/" + run + "/blind";
const exposed = new Set();
app.disable("etag");
app.disable("x-powered-by");
app.use((req, res, next) => {
  res.set({
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy":
      "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff",
  });
  if (req.headers.host !== host) return res.sendStatus(403);
  if (req.headers.authorization !== auth)
    return res.set("WWW-Authenticate", 'Basic realm="Blind"').sendStatus(401);
  if (
    req.method === "POST" &&
    (req.headers.origin !== "http://" + host || !req.is("application/json"))
  )
    return res.sendStatus(403);
  next();
});
app.use(
  express.static(fileURLToPath(new URL("./public/", import.meta.url)), {
    etag: false,
    lastModified: false,
  }),
);

// Reject additional fields, including fields nested inside order, messages or clauses.
function check(obj, keys) {
  if (
    !obj ||
    typeof obj !== "object" ||
    Array.isArray(obj) ||
    Object.keys(obj).some((k) => !keys.split(" ").includes(k))
  )
    throw Error();
}
function primitives(o, keys) {
  check(o, keys);
  if (Object.values(o).some((x) => x !== null && typeof x === "object"))
    throw Error();
}
function validatePage(data, offset) {
  check(data, "items total offset limit");
  if (
    !Array.isArray(data.items) ||
    data.offset !== offset ||
    data.limit !== 20 ||
    !Number.isSafeInteger(data.total) ||
    data.total < 0 ||
    data.items.length !== Math.min(20, Math.max(0, data.total - offset))
  )
    throw Error();
  for (const row of data.items) {
    const { order, clauses = [], customer_burst, ...rest } = row;
    primitives(
      rest,
      "received_at off_hours blind_id conversation step_index reply_index bot_reply bot_handoff replies_in_step",
    );
    if (
      !/^[a-f0-9]{64}$/.test(rest.blind_id) ||
      !Number.isInteger(rest.conversation) ||
      !Number.isInteger(rest.step_index) ||
      !Array.isArray(customer_burst) ||
      !Array.isArray(clauses)
    )
      throw Error();
    if (order != null) {
      const { items, ...fields } = order;
      primitives(
        fields,
        "order_id estimated_ship_date customer_requested_ship_date status defect_claim defective_qty",
      );
      if (!Array.isArray(items) || !items.every((x) => typeof x === "string"))
        throw Error();
    }
    for (const m of customer_burst)
      primitives(m, "type text marker sent_at_ms");
    for (const c of clauses) primitives(c, "clause_id title text");
  }
  for (const row of data.items) exposed.add(row.blind_id);
}
function annotation(body) {
  check(
    body,
    "blind_id category labels emotion should_handoff flexibility_score note",
  );
  const {
    blind_id,
    category,
    labels,
    emotion,
    should_handoff,
    flexibility_score,
    note = "",
  } = body;
  if (
    !exposed.has(blind_id) ||
    typeof category !== "string" ||
    !/^(N|R[1-9]|R10)$/.test(category) ||
    !Array.isArray(labels) ||
    labels.length < 1 ||
    labels.length > 3 ||
    new Set(labels).size !== labels.length ||
    !labels.every(
      (x) =>
        typeof x === "string" &&
        /^(A[1-4]|B[1-4]|[CD][1-5]|F[1-3]|G[1-4])$/.test(x),
    ) ||
    ![null, "E1", "E2", "E3"].includes(emotion) ||
    typeof should_handoff !== "boolean" ||
    ![null, 1, 2, 3, 4, 5].includes(flexibility_score) ||
    typeof note !== "string" ||
    note.length > 1000
  )
    throw Error();
  return JSON.stringify({ ...body, annotator: person });
}
app.use(express.json({ limit: "16kb" }), async (req, res) => {
  const writing = req.method === "POST" && req.url === "/api/blind/annotations";
  const page =
    req.method === "GET" &&
    /^\/api\/blind\?offset=(0|[1-9]\d{0,8})$/.exec(req.url);
  if (!page && !writing) return res.sendStatus(403);
  let body;
  if (writing) {
    try {
      body = annotation(req.body);
    } catch {
      return res.sendStatus(422);
    }
  }
  const offset = page ? Number(page[1]) : 0;
  try {
    const r = await fetch(
      upstream + (writing ? "/annotations" : "?offset=" + offset + "&limit=20"),
      {
        method: req.method,
        headers: { "X-API-Key": key, "Content-Type": "application/json" },
        body,
        redirect: "error",
        signal: AbortSignal.timeout(20000),
      },
    );
    if (!r.ok) {
      const wait = r.headers.get("retry-after");
      if (r.status === 429 && /^\d+$/.test(wait || ""))
        res.set("Retry-After", wait);
      return res.sendStatus(
        [401, 403, 404, 409, 422, 429, 503].includes(r.status) ? r.status : 502,
      );
    }
    const data = await r.json();
    if (writing) {
      if (data.ok !== true) throw Error();
      return res.json({ ok: true });
    }
    validatePage(data, offset);
    res.json(data);
  } catch {
    res.sendStatus(502);
  }
});
app.use((err, req, res, next) => res.sendStatus(400));
app.listen(3211, "127.0.0.1", () =>
  console.log("http://" + host + " 帳號 blind，本次密碼 " + password),
);
