// Browser client. /api must point to an authenticated, same-origin server proxy.
// Never put the platform X-API-Key in browser code.
async function request(path, method = "GET", body, version) {
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (version) headers["If-Match"] = version;
  const response = await fetch("/api/scenarios" + path, {
    method, headers, credentials: "same-origin", cache: "no-store",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const json = await response.json().catch(() => null);
  if (!response.ok || !json) {
    const detail = json?.detail;
    const message = Array.isArray(detail) ? detail[0]?.msg : detail?.message;
    throw Object.assign(new Error(message || "無法讀取或儲存考題"), {
      status: response.status, detail, retryAfter: response.headers.get("Retry-After"),
    });
  }
  return { data: json, etag: response.headers.get("ETag") };
}

function pathFor(id) {
  if (!/^SC-[A-Za-z0-9][A-Za-z0-9_-]{0,59}$/.test(id)) throw new Error("考題編號格式錯誤");
  return "/" + encodeURIComponent(id);
}

export const questions = {
  list: tag => request(tag ? "?tag=" + encodeURIComponent(tag) : ""),
  load: id => request(pathFor(id)),
  create: draft => request("", "POST", draft),
  copy({ id, ...draft }) {
    return request("", "POST", { ...draft, title: draft.title + "（副本）" });
  },
  update({ data, etag }) {
    if (!etag) throw new Error("缺少版本資訊，請確認代理伺服器有轉送 ETag");
    return request(pathFor(data.id), "PUT", data, etag);
  },
};
