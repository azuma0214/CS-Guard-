type Any = Record<string, any>;
let fixtures: Any = (window as any).offline,
  wait = 0;

let original: any;
export function demoInfo(id?: string) {
  if (!fixtures) return null;
  const pack = ["pass", "fail", "needs_review", "error"]
    .map((k) => fixtures[k])
    .find((p) => p?.report?.run_id === id);
  return { question: original, detail: pack?.detail };
}
const versions = new Map<string, number>(),
  pending = new Map<string, number>();
export const choices = ["DEMO-001", "DEMO-002", "DEMO-003", "DEMO-004"];
export const labels = ["通過", "未通過", "待覆核", "評審逾時"];
function local(
  path: string,
  method: string,
  body: any,
  etag: string | undefined,
  example: string,
) {
  const packs = ["pass", "fail", "needs_review", "error"].map(
    (k) => fixtures[k],
  );
  original ??= structuredClone(fixtures.scenarios[0]);
  const bank = fixtures.scenarios,
    u = new URL(path, "http://offline"),
    [, kind, id, part] = u.pathname.split("/");
  const ok = (data: any, tag = "", status = 200) => ({
    data: structuredClone(data),
    tag,
    status,
  });
  const fail = (status: number, message: string): never => {
    throw Object.assign(Error(message), { status });
  };
  const page = (items: any[]) => {
    const offset = Number(u.searchParams.get("offset")),
      limit = Number(u.searchParams.get("limit")) || 20;
    return ok({
      items: items.slice(offset, offset + limit),
      total: items.length,
      offset,
      limit,
    });
  };
  if (kind === "config")
    return ok({
      live: false,
      write: true,
      internal: true,
      review: true,
      reviewer: "review:demo",
      approved: [],
    });
  if (kind === "scenarios") {
    if (method === "GET" && !id) return ok(bank);
    let code = id || body?.id || "SC-D" + (bank.length + 1);
    let i = bank.findIndex((x: any) => x.id === code);
    const version = () => '"' + (versions.get(code) || 1) + '"';
    if (method === "POST") {
      if (i >= 0) return fail(409, "題號重複");
      i = bank.length;
    } else if (i < 0) return fail(404, "找不到原題");
    if (method === "PUT" && etag !== version())
      return fail(412, "版本已更新，請比對最新內容");
    if (method !== "GET") {
      bank[i] = structuredClone({ ...body, id: code });
      versions.set(code, (versions.get(code) || 1) + 1);
    }
    return ok(bank[i], version(), method === "POST" ? 201 : 200);
  }
  if (kind === "turns")
    return ok(
      packs.find((p) => p.detail.turn.turn_id === id)?.detail ||
        fail(404, "查無回合"),
    );
  if (kind === "annotations" && method === "POST") {
    const p = packs.find((x) => x.detail.turn.turn_id === body.turn_id);
    if (!p?.detail.verdict) return fail(404, "查無判定");
    const items = p.annotations.items;
    const record = { ...body, annotator: "review:demo" };
    const index = items.findIndex((x: any) => x.annotator === record.annotator && x.turn_id === record.turn_id);
    if (index < 0) items.push(record);
    else items[index] = record;
    p.annotations.total = p.detail.annotation_count = items.length;
    for (const c of p.report.cases)
      if (c.turn.turn_id === record.turn_id) c.annotation_count = items.length;
    return ok({ ok: true });
  }
  if (method === "POST") {
    pending.set(example, Date.now());
    return ok({ run_id: example, status: "queued" }, "", 202);
  }
  if (!id) {
    const status = u.searchParams.get("status");
    return page(
      packs
        .flatMap((p) => p.history.items)
        .reverse()
        .filter((x) => !status || x.status === status),
    );
  }
  const p = packs.find((p) => p.run.run_id === id);
  if (!p) return fail(404, "找不到該示範批次");
  if (part === "annotations") return page(p.annotations.items);
  const elapsed = Date.now() - (pending.get(id) || 0);
  if (elapsed < 2700) {
    if (part) return fail(409, "執行中");
    return ok({
      run_id: id,
      status: "running",
      summary: {
        processed: 0,
        total: 1,
        progress_pct: Math.floor(elapsed / 27),
      },
    });
  }
  return ok(part ? p.report : p.run);
}
export async function api(
  path: string,
  method = "GET",
  body?: unknown,
  etag?: string,
  signal?: AbortSignal,
  example = "DEMO-001",
): Promise<{ data: any; tag: string; status: number }> {
  if (fixtures) return local(path, method, body, etag, example);
  if (Date.now() < wait) throw Error("額度限制，請稍後再試");
  const r = await fetch("/api" + path, {
    method,
    signal,
    cache: "no-store",
    body: body ? JSON.stringify(body) : undefined,
    headers: {
      "Content-Type": "application/json",
      ...(etag ? { "If-Match": etag } : {}),
    },
  });
  const data = await r.json().catch(() => null);
  const seconds = Number(r.headers.get("Retry-After")) || 1;
  if (r.status === 429) wait = Date.now() + 1000 * seconds;
  const messages: Record<number, string> = {
    401: "請重新登入或檢查伺服器金鑰",
    403: "權限不足",
    404: "查無資源，請確認編號與後端版本",
    409: "批次尚未完成或題號已使用",
    412: "版本衝突，草稿已保留。請比對最新版本",
    422: "欄位錯誤",
    429: "額度限制，請等待 " + seconds + " 秒",
    503: "服務未就緒，請檢查設定",
  };
  if (!r.ok || !data)
    throw Object.assign(
      Error(
        (messages[r.status] || r.status) +
          " " +
          (data?.detail?.message || JSON.stringify(data?.detail || "")),
      ),
      { status: r.status },
    );
  if (path === "/config" && data.fixtures) {
    fixtures = data.fixtures;
    return local(path, method, body, etag, example);
  }
  return { data, tag: r.headers.get("ETag") || "", status: r.status };
}
