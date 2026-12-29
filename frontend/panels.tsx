import { Review, Count, useReview } from "./Review";
import { Snapshot } from "./Snapshot";
import { useState, useEffect } from "react";
import { api } from "./client";
export const statuses: Record<string, string> = {
  queued: "排隊中",
  running: "執行中",
  done: "已完成",
  error: "執行異常",
};
export function useGet(path: string, revision = 0) {
  const [rev, retry] = useState(0),
    [res, set] = useState<{ path: string; data?: any; error?: string }>({
      path: "",
    });
  useEffect(() => {
    if (!path) return;
    const c = new AbortController();
    set({ path });
    api(path, "GET", undefined, undefined, c.signal)
      .then(({ data }) => {
        if (!c.signal.aborted) set({ path, data });
      })
      .catch((e) => {
        if (!c.signal.aborted) set({ path, error: e.message });
      });
    return () => c.abort();
  }, [path, rev, revision]);
  return {
    data: res.path === path ? res.data : null,
    info: !path ? null : res.path === path && res.error ? (
      <p role="alert">
        {res.error} <button onClick={() => retry(rev + 1)}>重試</button>
      </p>
    ) : res.path !== path || !res.data ? (
      <p>載入中…</p>
    ) : null,
    reload: () => retry(rev + 1),
  };
}
export function Records({
  batch,
  onOpen,
}: {
  batch?: string;
  onOpen?: (id: string) => void;
}) {
  const [offset, move] = useState(0),
    [status, filter] = useState(""),
    [limit, size] = useState(batch ? 20 : 2);
  const reviews = useReview();
  const { data, info, reload } = useGet(
    (batch ? "/runs/" + encodeURIComponent(batch) + "/annotations" : "/runs") +
      "?offset=" +
      offset +
      "&limit=" +
      limit +
      (status ? "&status=" + status : ""),
    reviews?.revision,
  );
  return (
    <section>
      <div className="row">
        <h2>{batch ? "人工標註紀錄" : "歷史測試紀錄"}</h2>
        {!batch && (
          <select
            aria-label="篩選狀態"
            value={status}
            onChange={(e) => {
              filter(e.target.value);
              move(0);
            }}
          >
            <option value="">全部狀態</option>
            {Object.entries(statuses).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        )}
        <button className="ml-auto" onClick={reload}>
          重新整理
        </button>
      </div>
      {info}
      {data && (
        <>
          {data.items.map((x: any) =>
            batch ? (
              <div className="item" key={x.turn_id + x.annotator}>
                <b>{x.annotator}</b>
                {x.turn_id}　{x.category}　{x.note}
                <details>
                  <summary>完整標註</summary>
                  <pre className="whitespace-pre-wrap">
                    {JSON.stringify(x, null, 2)}
                  </pre>
                </details>
              </div>
            ) : (
              <div className="item" key={x.run_id}>
                <b>{x.run_id}</b>
                <small>
                  {new Date(x.created_at).toLocaleString("zh-TW", {
                    timeZone: "Asia/Taipei",
                  })}{" "}
                  台北
                </small>
                <span className="mark">{statuses[x.status]}</span>
                {x.processed}/{x.total} 題　{x.progress_pct ?? "—"}%　異常{" "}
                {x.error_count}
                <button className="ml-auto" onClick={() => onOpen?.(x.run_id)}>
                  {["done", "error"].includes(x.status)
                    ? "查看報告"
                    : "查看進度"}
                </button>
              </div>
            ),
          )}
          {!data.items.length && <p>沒有符合的紀錄</p>}
          <div className="row mt-4">
            <small>共 {data.total} 筆</small>
            <select
              aria-label="每頁筆數"
              value={limit}
              onChange={(e) => {
                size(+e.target.value);
                move(0);
              }}
            >
              {[2, 10, 20, 50].map((i) => (
                <option value={i} key={i}>
                  每頁 {i} 筆
                </option>
              ))}
            </select>
            <button
              disabled={!offset}
              onClick={() => move(Math.max(0, offset - limit))}
            >
              上一頁
            </button>
            <button
              disabled={
                offset + data.items.length >= data.total || !data.items.length
              }
              onClick={() => move(offset + limit)}
            >
              下一頁
            </button>
          </div>
        </>
      )}
    </section>
  );
}
export function Detail({
  id,
  batch,
  only = false,
}: {
  id: string;
  batch: string;
  only?: boolean;
}) {
  const { data: x, info } = useGet("/turns/" + encodeURIComponent(id));
  if (!x) return info;
  if (x.turn.turn_id !== id || x.turn.run_id !== batch)
    return <p>資料與批次不符</p>;
  const v = x.verdict;
  const action = v && <Review key={id} id={id} ai={v.category} />;
  if (only) return <><Snapshot data={x} />{action}</>;
  return (
    <article className="bg-slate-50 p-4 my-3 rounded-xl">
      <small>{id}</small>
      <p>
        客戶　
        {x.turn.customer_burst.map((m: any) => m.text || m.marker).join(" ／ ")}
      </p>
      <p>客服　{x.turn.bot_reply || "未回覆"}</p>
      <p>
        實際轉接　{x.turn.bot_handoff ? "是" : "否"}　標註 <Count id={id} fallback={x.annotation_count} />{" "}
        人
      </p>
      {v ? (
        <>
          <b>
            {v.verdict}　{v.category}　{v.reason}
          </b>
          <p>
            信心度{" "}
            {v.confidence == null
              ? "無資料"
              : Math.round(v.confidence * 100) + "%"}
          </p>
        </>
      ) : (
        <b>
          無判定　{x.error?.stage} / {x.error?.code}
        </b>
      )}
      <Snapshot data={x} />
      {action}
      {x.retrieval_mode === "all" && x.retrieved.length > 0 ? (
        <p>條文來源：全部 {x.retrieved.length} 條</p>
      ) : (
        <p>檢索編號　{x.retrieved.join("、") || "無"}</p>
      )}
    </article>
  );
}
export function Turns({ batch }: { batch: string }) {
  const { data, info } = useGet("/runs/" + encodeURIComponent(batch)),
    [id, set] = useState("");
  return (
    <section>
      <h2>全部回合</h2>
      {info}
      {data?.turns?.map((x: any) => (
        <div className="border-t pt-3 mt-3" key={x.turn_id}>
          <button onClick={() => set(id === x.turn_id ? "" : x.turn_id)}>
            {id === x.turn_id ? "收起詳情" : "查看回合"}　{x.scenario_id} · 步驟{" "}
            {x.step_index + 1}
          </button>
          {id === x.turn_id && <Detail id={id} batch={batch} />}
        </div>
      ))}
      {data && !data.turns?.length && <p>本批沒有對話</p>}
    </section>
  );
}

export function Editor({
  raw,
  set,
}: {
  raw: string;
  set: (s: string) => void;
}) {
  let x: any;
  try {
    x = JSON.parse(raw);
    if (
      !Array.isArray(x.steps) ||
      !x.steps.every(
        (s: any) =>
          Array.isArray(s.burst) &&
          s.burst.every((m: any) => m && typeof m === "object") &&
          ["labels", "must_mention"].every(
            (k) => !s.expected?.[k] || Array.isArray(s.expected[k]),
          ),
      ) ||
      (x.tags && !Array.isArray(x.tags))
    )
      throw Error();
  } catch {
    return <p>請在完整 JSON 修正格式</p>;
  }
  const update = () => set(JSON.stringify(x, null, 2));
  const input = (name: string, value: string, change: (v: string) => void) => (
    <label className="flex-wrap my-2">
      {name}
      <input
        className="flex-1 min-w-32"
        value={value || ""}
        onChange={(e) => {
          change(e.target.value);
          update();
        }}
      />
    </label>
  );
  return (
    <>
      <div className="row">
        {input("標題", x.title, (v) => (x.title = v))}
        {input("訂單", x.order_ref, (v) => (x.order_ref = v || null))}
        {input("標籤", x.tags?.join(","), (v) => (x.tags = v.split(/[,，]/)))}
        <select
          aria-label="題目通道"
          value={x.channel || "chat"}
          onChange={(e) => {
            x.channel = e.target.value;
            update();
          }}
        >
          {["chat", "form", "email"].map((v) => (
            <option key={v}>{v}</option>
          ))}
        </select>
      </div>
      {x.steps.map((s: any, i: number) => {
        const a = s.expected ?? {};
        const patch = (key: string, value: unknown) => {
          s.expected = { ...s.expected, [key]: value };
        };
        return (
          <article key={i} className="bg-slate-50 p-4 rounded-lg my-3">
            <div className="row">
              <b>對話步驟 {i + 1}</b>
              <button
                disabled={x.steps.length === 1}
                onClick={() => {
                  x.steps.splice(i, 1);
                  update();
                }}
              >
                移除步驟
              </button>
            </div>
            {s.burst.map((m: any, j: number) => (
              <div className="row" key={j}>
                <select
                  aria-label="訊息類型"
                  value={m.type || "text"}
                  onChange={(e) => {
                    m.type = e.target.value;
                    m.marker = "";
                    m.text = "";
                    update();
                  }}
                >
                  {["text", "image_marker", "order_card", "product_card"].map(
                    (v) => (
                      <option key={v}>{v}</option>
                    ),
                  )}
                </select>
                {m.type && m.type !== "text"
                  ? input("附件", m.marker, (v) => (m.marker = v))
                  : input("客戶", m.text, (v) => (m.text = v))}
                <label>
                  毫秒
                  <input
                    className="w-24"
                    type="number"
                    min="0"
                    value={m.sent_at_ms ?? 0}
                    onChange={(e) => {
                      m.sent_at_ms = +e.target.value;
                      update();
                    }}
                  />
                </label>
                <button
                  disabled={s.burst.length < 2}
                  onClick={() => {
                    s.burst.splice(j, 1);
                    update();
                  }}
                >
                  移除
                </button>
              </div>
            ))}
            <button
              onClick={() => {
                s.burst.push({
                  text: "",
                  sent_at_ms: (s.burst.at(-1)?.sent_at_ms || 0) + 500,
                });
                update();
              }}
            >
              ＋ 連發訊息
            </button>
            <details>
              <summary>進階判定設定 · 步驟 {i + 1}</summary>
              {input("預期分類", a.labels?.join(","), (v) =>
                patch("labels", v.split(/[,，]/)),
              )}
              {input("必要內容", a.must_mention?.join(","), (v) =>
                patch("must_mention", v.split(/[,，]/)),
              )}
              <label>
                <input
                  type="checkbox"
                  checked={!!a.must_handoff}
                  onChange={(e) => {
                    patch("must_handoff", e.target.checked);
                    update();
                  }}
                />
                應轉真人
              </label>
            </details>
          </article>
        );
      })}
      <button
        onClick={() => {
          x.steps.push({ burst: [{ text: "", sent_at_ms: 0 }], expected: {} });
          update();
        }}
      >
        ＋ 新增步驟
      </button>
    </>
  );
}
