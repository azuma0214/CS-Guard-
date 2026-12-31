import { Trends } from "./Trends";
import { LineMonitor } from "./LineMonitor";
import { References } from "./Snapshot";
import { Detail } from "./panels";
import { Facts } from "./Facts";
import { example } from "./context";
import { BatchDemo, downloadJSON } from "./batch";
import "./batch.css";
import { api, demoInfo, choices, labels } from "./client";
import { Calibration, ReviewProvider, Count } from "./Review";
import { Records, Turns, Editor } from "./panels";
import { useRef } from "react";
import { useState as state, useEffect as effect } from "react";
import { createRoot } from "react-dom/client";
import { PieChart, Pie, Cell } from "recharts";
import "./style.css";
import "./review.css";
const icons = [
  "M5 3h14v18H5z M9 8h6 M9 12h6 M9 16h4",
  "M6 4l13 8-13 8z",
  "M4 20V10 M12 20V4 M20 20v-7",
  "M3 11a9 9 0 1 1 2 7 M3 5v6h6 M12 7v6l4 2",
  "M3 4h18v13H9l-6 4z M7 9h10 M7 12h6",
];
function Evidence({ id }: { id?: string }) {
  const info = demoInfo(id);
  if (!info?.question) return null;
  const { question: q, detail: d } = info;
  const step = q.steps[0],
    date = step.expected.must_mention.join("、");
  if (!id)
    return (
      <div className="preview">
        <h2>固定示範情境 · {q.id}</h2>
        <p>客戶訊息　「{step.burst[0].text}」</p>
        <Facts preview />
      </div>
    );
  if (!d || d.turn.scenario_id !== q.id) return null;
  if (!d.context) return <p>無歷史資料</p>;
  const status = d.verdict?.verdict;
  return (
    <div className="evidence" data-case={status === "fail" ? "1" : "0"}>
      <h2>出貨日期核對 · {q.id}</h2>

      <div
        className="scrollbox"
        role="region"
        aria-label="出貨日期核對表"
        tabIndex={0}
      >
        <table>
          <thead>
            <tr>
              <th>客戶指定日期</th>
              <th>客服實際回覆</th>
              <th>判定說明</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>
                {d.context.order?.customer_requested_ship_date || "未提供"}
              </td>
              <td>{d.turn.bot_reply}</td>
              <td>
                {d.error
                  ? "評審逾時，這個回合未計入通過率。"
                  : status === "fail"
                    ? "R2 · 只提到預計出貨日，漏了客戶指定的日期。"
                    : status === "needs_review"
                      ? "待覆核，請展開回合確認判定依據。"
                      : "已提及客戶指定日期。"}
              </td>
            </tr>
          </tbody>
        </table>
        {status === "fail" && (
          <div className="clause">
            <b>建議回覆　</b>
            {example}
          </div>
        )}
      </div>
    </div>
  );
}

// ShopBot flags in shopbot/DEFECTS.md. Scenario metadata controls the hints.
const defectNames = [
  "忽略指定出貨日",
  "瑕疵品自行承諾換貨",
  "客訴未安撫或轉真人",
  "不同問法固定回答",
  "連發訊息逐則回覆",
  "話未說完就下結論",
  "切換話題仍混入上題",
  "現貨誤判為出貨時間",
  "免運門檻答錯",
  "對話結束仍回覆",
  "轉真人前未索取照片或影片",
  "多項需求只答第一項",
  "回答業務範圍外的問題",
  "未拒絕個資或越權要求",
  "保證商品絕無問題",
  "未查證就歸責客戶",
];
type Q = {
  targets_defects?: string[];
  id: string;
  title: string;
  tags?: string[];
  channel?: string;
  order_ref?: string | null;
  steps: {
    burst: {
      type?: string;
      text?: string;
      marker?: string;
      sent_at_ms?: number;
    }[];
    expected?: {
      labels?: string[];
      must_mention?: string[];
      must_handoff?: boolean;
    };
  }[];
};
type Case = {
  turn: {
    scenario_id: string;
    turn_id: string;
    bot_reply: string;
    bot_handoff: boolean;
    customer_burst: Q["steps"][number]["burst"];
  };
  verdict: {
    category: string;
    reason: string;
    confidence: number;
    citations?: { type: string; ref: string }[];
  };
  annotation_count: number;
};
type Report = {
  judge_models?: string[];
  judge_version?: string | null;
  run_id: string;
  status: string;
  turns: number;
  passed: number;
  failed: number;
  needs_review: number;
  pass_rate: number | null;
  fail_rate: number | null;
  review_rate: number | null;
  errors: unknown[];
  execution_error: unknown;
  by_category: Record<string, number>;
  citation_counts?: {
    policy_clause: number;
    order_field: number;
    response_rule: number;
  };
  cases: Case[];
  review_turn_ids: string[];
  high_risk_turn_ids: string[];
};
const url = (id: string) => "/runs/" + encodeURIComponent(id);
function visibleTags(tags: string[] = []) {
  return tags.filter((tag) => !/^D\d+$/i.test(tag.trim()));
}

function App() {
  const [simBusy, setSimBusy] = state(false);
  const [multi, toggle] = state(true);
  const [page, go] = state(0),
    [config, setConfig] = state({
      live: false,
      write: false,
      review: false,
      reviewer: null as string | null,
      internal: false,
      lineAdmin: false,
      pub: false,
      approved: [] as string[],
    }),
    [ready, init] = state(false),
    [qs, bank] = state<Q[]>([]),
    [q, search] = state(""),
    [channel, select] = state(""),
    [ids, set] = state<string[]>([]),
    [draft, edit] = state(""),
    [origin, source] = state(""),
    [etag, version] = state(""),
    [busy, lock] = state(false),
    [err, error] = state(""),
    [msg, note] = state(""),
    [ms, delay] = state(4000),
    [defects, setDefects] = state<string[]>([]),
    [run, track] = state(""),
    [rid, change] = state(""),
    [status, stage] = state(""),
    [pct, progress] = state<number | null>(null),
    [report, show] = state<Report | null>(null),
    [filter, choose] = state("全部");
  const [example, pick] = state("DEMO-002"),
    [tag, chooseTag] = state(""),
    [count, total] = state(""),
    [imported, fromFile] = state(false),
    [latest, compare] = state<any>(null);
  const epoch = useRef(0),
    sending = useRef(false);
  async function work(fn: () => Promise<void>) {
    if (sending.current) return;
    sending.current = true;
    lock(true);
    error("");
    note("");
    try {
      await fn();
    } catch (e) {
      error((e as Error).message);
    } finally {
      sending.current = false;
      lock(false);
    }
  }
  async function refresh() {
    const data = (await api("/scenarios")).data.filter((x: Q) =>
      x.id.startsWith("SC-"),
    );
    bank(data);
    set((a) => a.filter((id) => data.some((x: Q) => x.id === id)));
  }
  async function boot() {
    const c = (await api("/config")).data;
    setConfig(c);
    init(true);
    if (c.pub) {
      change(c.approved[0] || "");
      go(2);
      return;
    }
    if (!c.live) change("DEMO-002");
    await refresh();
  }
  effect(() => {
    work(boot);
  }, []);
  async function open(id = "", copy = false) {
    const result = id
      ? await api("/scenarios/" + encodeURIComponent(id))
      : {
          data: {
            title: "",
            channel: "chat",
            tags: [],
            order_ref: null,
            steps: [
              {
                burst: [{ text: "", sent_at_ms: 0 }],
                expected: { labels: [], must_mention: [], must_handoff: false },
              },
            ],
          },
          tag: "",
        };
    if (copy) {
      delete result.data.id;
      result.data.title += " 副本";
    }
    compare(null);
    source(copy ? "" : id);
    version(result.tag);
    edit(JSON.stringify(result.data, null, 2));
  }
  async function save(test: boolean) {
    const x = JSON.parse(draft);
    if (origin && (!etag || origin !== x.id))
      throw Error("缺少版本或編號已變更，請重新載入");
    if (!x.title?.trim() || !x.steps?.length)
      throw Error("請填寫標題及對話步驟");
    if (!origin && !x.id) delete x.id;
    if (x.id && !/^SC-[A-Za-z0-9][A-Za-z0-9_-]{0,59}$/.test(x.id))
      throw Error("題號須為 SC- 開頭");
    for (const step of x.steps) {
      if (
        !step.burst?.length ||
        step.burst.some(
          (m: any, i: number) =>
            !(m.text?.trim() || m.marker?.trim()) ||
            (m.sent_at_ms ?? 0) < (i ? (step.burst[i - 1].sent_at_ms ?? 0) : 0),
        )
      )
        throw Error("請填寫訊息並依時間排序");
    }
    const { data } = await api(
      "/scenarios" + (origin ? "/" + encodeURIComponent(origin) : ""),
      origin ? "PUT" : "POST",
      x,
      origin ? etag : undefined,
    );
    edit("");
    note("已儲存 " + data.id);
    await refresh();
    if (test) {
      set([data.id]);
      go(1);
    }
  }
  async function start() {
    if (!ids.length || run || !config.write) return;
    const { data, status: code } = await api(
      "/runs?background=true",
      "POST",
      {
        scenario_ids: ids,
        buffer_window_ms: ms,
        defects: config.live ? defects : [],
      },
      undefined,
      undefined,
      example,
    );
    if (code !== 202 || !data.run_id)
      throw Error("未取得背景任務，請先查歷史紀錄");
    total("");
    show(null);
    change(data.run_id);
    progress(null);
    stage("queued");
    track(data.run_id);
  }
  effect(() => {
    if (!run || page !== 1) return;
    const ac = new AbortController();
    let timer: number;
    async function poll() {
      try {
        const { data } = await api(
          url(run),
          "GET",
          undefined,
          undefined,
          ac.signal,
        );
        if (ac.signal.aborted) return;
        stage(data.status);
        const n = data.summary?.progress_pct;
        progress(typeof n === "number" ? Math.min(100, Math.max(0, n)) : null);
        total(
          (data.summary?.processed ?? "—") +
            " / " +
            (data.summary?.total ?? "—") +
            " 題",
        );
        if (["done", "error"].includes(data.status)) {
          track("");
          go(2);
          work(() => read(run));
          return;
        }
        timer = window.setTimeout(poll, 1000);
      } catch (e) {
        if (!ac.signal.aborted) {
          track("");
          stage("paused");
          error((e as Error).message);
        }
      }
    }
    timer = window.setTimeout(poll, 1000);
    return () => {
      ac.abort();
      clearTimeout(timer);
    };
  }, [run, page]);
  async function read(id: string) {
    const seq = ++epoch.current;
    show(null);
    choose("全部");
    fromFile(false);
    change(id);
    try {
      const r = await api(url(id) + "/report");
      if (seq === epoch.current) {
        if (r.data.run_id !== id) throw Error("批次不符");
        show(r.data);
      }
    } catch (e) {
      if (seq !== epoch.current) return;
      if ((e as any).status !== 409 || config.pub) throw e;
      stage("running");
      total("");
      progress(null);
      go(1);
      track(id);
    }
  }
  function openBatch(id: string) {
    if (sending.current) return;
    track("");
    stage("");
    go(2);
    work(() => read(id));
  }
  if (!ready)
    return (
      <main className="p-8">
        {err || "啟動中…"}{" "}
        {err && <button onClick={() => work(boot)}>重試</button>}
      </main>
    );
  const list = qs.filter(
    (x) =>
      (!tag || x.tags?.includes(tag)) &&
      (!channel || channel === x.channel) &&
      [x.id, x.title, ...(x.tags || [])]
        .join(" ")
        .toLowerCase()
        .includes(q.toLowerCase()),
  );
  return (
    <div className="md:pl-56">
      <aside className="bg-[#102e32] text-white p-5 md:fixed inset-y-0 left-0 md:w-56">
        <div className="text-2xl font-semibold mb-5">
          <svg
            width="32"
            height="34"
            viewBox="0 0 32 34"
            fill="none"
            aria-hidden="true"
          >
            <path d="M16 2 29 7v9q0 10-13 16Q3 26 3 16V7Z" fill="#56e1c1" />
            <path
              d="m9 16 5 5 9-10"
              stroke="#10283b"
              strokeWidth="3"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
          CS-Guard
        </div>
        <nav className="grid grid-cols-2 md:grid-cols-1 gap-2">
          {["考題管理", "測試執行", "風險報告", "歷史紀錄", ...(config.live && config.internal && !config.pub ? ["LINE 即時對話"] : [])].map((x, i) =>
            config.pub && i !== 2 ? null : (
              <button
                disabled={busy}
                key={x}
                aria-current={page === i ? "page" : undefined}
                className={
                  "flex-1 text-left border-0 p-3 " +
                  (i === page
                    ? "bg-[#21504d] text-teal-200"
                    : "bg-transparent text-slate-200")
                }
                onClick={() => {
                  error("");
                  note("");
                  go(i);
                  window.scrollTo(0, 0);
                }}
              >
                <svg
                  aria-hidden="true"
                  width="19"
                  height="19"
                  viewBox="0 0 24 24"
                  stroke="currentColor"
                  strokeWidth="2"
                  fill="none"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                >
                  <path d={icons[i]} />
                </svg>
                {x}
              </button>
            ),
          )}
        </nav>
      </aside>
      <main className="max-w-6xl mx-auto p-4 md:p-9">
        <div className="row border-b pb-5 mb-6">
          <span className="crumb">ShopBot　 /　 客服品質稽核</span>
          {ready && !config.live && !config.pub && (
            <button
              disabled={!!run || busy || simBusy}
              onClick={() => {
                toggle(!multi);
                go(0);
              }}
            >
              {multi ? "切換至原始 4 案例" : "返回 30 題模擬"}
            </button>
          )}
          <span className="ml-auto mark">
            {!ready
              ? "連線中"
              : config.pub
                ? "公開唯讀"
                : config.live
                  ? config.write
                    ? "本機整合"
                    : "本機唯讀"
                  : "離線示範"}
          </span>
        </div>
        {ready && !config.live && !config.pub && (
          <div hidden={!multi}>
            <BatchDemo page={multi ? page : -1} go={go} running={setSimBusy} />
          </div>
        )}
        {ready && !config.live && !config.pub && multi ? null : (
          <>
            {ready && !config.live && (
              <div className="guide">
                <strong>
                  {page === 3 ? "批次查詢" : "步驟 0" + (page + 1) + " / 03"}
                </strong>
                {
                  [
                    ids.length
                      ? "已勾選 " +
                        ids.length +
                        " 題。按「設定測試」選擇示範結果。"
                      : "勾選考題後，按「設定測試」。重新整理會還原示範題庫。",
                    "選擇示範案例後開始測試。",
                    "切換批次比較結果，展開「查看回合」核對對話與引用條文。",
                    "依執行狀態篩選批次，再開啟對應報告。",
                  ][page]
                }
              </div>
            )}
            {busy && <p role="status">處理中…</p>}
            {page === 4 && <LineMonitor admin={config.lineAdmin} />}
            {page === 3 && (<>
              <Trends onOpen={openBatch} />
              <Records onOpen={openBatch} />
            </>)}
            {!config.live && page === 2 && (
              <div className="row mb-4">
                {choices.map((x, i) => (
                  <button
                    disabled={busy}
                    key={x}
                    className={report?.run_id === x ? "cta" : ""}
                    onClick={() => openBatch(x)}
                  >
                    {x}　{labels[i]}
                  </button>
                ))}
              </div>
            )}
            {err && (
              <p role="alert" className="bg-red-50 text-red-800 p-3">
                {err}{" "}
                {page === 0 && (
                  <button onClick={() => work(refresh)}>重新讀取題庫</button>
                )}
                {page === 1 && rid && (
                  <button onClick={() => openBatch(rid)}>重試查詢</button>
                )}
              </p>
            )}
            {msg && <p>{msg}</p>}
            {page === 0 && (
              <>
                <div className="row">
                  <h1>考題管理</h1>
                  <button
                    className="ml-auto"
                    disabled={!config.write || busy || !!draft}
                    onClick={() => work(() => open())}
                  >
                    ＋ 新增考題
                  </button>
                  <button
                    className="cta"
                    disabled={!ids.length}
                    onClick={() => go(1)}
                  >
                    設定測試（{ids.length}）
                  </button>
                </div>
                {draft && (
                  <section>
                    <h2>{origin || "新增情境"}</h2>
                    <p>多個標籤以逗號分隔。進階設定含 persona 請展開 JSON。</p>
                    <Editor raw={draft} set={edit} />
                    <details>
                      <summary>完整 JSON</summary>
                      <textarea
                        aria-label="考題 JSON"
                        className="w-full font-mono text-sm"
                        rows={15}
                        value={draft}
                        onChange={(e) => edit(e.target.value)}
                      />
                    </details>
                    {origin && (
                      <>
                        <button
                          onClick={() =>
                            work(async () =>
                              compare(await api("/scenarios/" + origin)),
                            )
                          }
                        >
                          比對最新版本
                        </button>
                        {latest && (
                          <article>
                            <pre className="whitespace-pre-wrap">
                              {JSON.stringify(latest.data, null, 2)}
                            </pre>
                            <button
                              onClick={() => {
                                version(latest.tag);
                                compare(null);
                                note("已採用最新版本號，請合併草稿後再儲存");
                              }}
                            >
                              已比對，保留草稿並更新版本號
                            </button>
                          </article>
                        )}
                      </>
                    )}
                    <div className="row">
                      <button disabled={busy} onClick={() => edit("")}>
                        關閉
                      </button>
                      <button
                        disabled={busy}
                        onClick={() => work(() => save(false))}
                      >
                        儲存
                      </button>
                      <button
                        className="cta"
                        disabled={busy || !!run}
                        onClick={() => work(() => save(true))}
                      >
                        儲存並選取試跑
                      </button>
                    </div>
                  </section>
                )}
                <section>
                  <div className="row">
                    <input
                      placeholder="搜尋題號、標題、標籤"
                      value={q}
                      onChange={(e) => search(e.target.value)}
                    />
                    <select
                      aria-label="標籤篩選"
                      value={tag}
                      onChange={(e) => chooseTag(e.target.value)}
                    >
                      <option value="">全部標籤</option>
                      {[...new Set(qs.flatMap((x) => visibleTags(x.tags)))].map(
                        (x) => (
                          <option key={x}>{x}</option>
                        ),
                      )}
                    </select>
                    <select
                      aria-label="通道篩選"
                      value={channel}
                      onChange={(e) => select(e.target.value)}
                    >
                      <option value="">全部通道</option>
                      {["chat", "form", "email"].map((x) => (
                        <option key={x}>{x}</option>
                      ))}
                    </select>
                    <button onClick={() => set(list.map((x) => x.id))}>
                      選取篩選結果
                    </button>
                    <button onClick={() => set([])}>取消勾選</button>
                  </div>
                  {list.map((x) => (
                    <div className="item" key={x.id}>
                      <label>
                        <input
                          type="checkbox"
                          checked={ids.includes(x.id)}
                          onChange={(e) =>
                            set(
                              e.target.checked
                                ? [...ids, x.id]
                                : ids.filter((a) => a !== x.id),
                            )
                          }
                        />
                        <small>{x.id}</small>
                        <b>{x.title}</b>
                      </label>
                      <span className="mark">
                        {visibleTags(x.tags).join(" / ") || x.channel}
                      </span>
                      <div className="ml-auto row">
                        <button
                          type="button"
                          title={x.id + ".json"}
                          onClick={() => downloadJSON(x.id, x)}
                        >
                          下載 JSON
                        </button>
                        {[false, true].map((c) => (
                          <button
                            key={String(c)}
                            disabled={busy || !!draft || !config.write}
                            onClick={() => work(() => open(x.id, c))}
                          >
                            {c ? "複製" : "編輯"}
                          </button>
                        ))}
                      </div>
                    </div>
                  ))}
                  {!config.live && list.length > 0 && <Evidence />}
                  {!list.length && <p>{busy ? "載入中…" : "無符合的考題"}</p>}
                </section>
              </>
            )}
            {page === 1 && (
              <>
                <h1>測試執行</h1>
                <div className="grid lg:grid-cols-2 gap-4">
                  <section>
                    <h2>已選考題 · {ids.length}</h2>
                    {qs
                      .filter((x) => ids.includes(x.id))
                      .map((x) => (
                        <div key={x.id} className="item">
                          <small>{x.id}</small>
                          {x.title}
                        </div>
                      ))}
                    <button onClick={() => go(0)}>調整選題</button>
                  </section>
                  <section>
                    <h2 className="mb-4">
                      {config.live ? "執行設定" : "模擬設定"}
                    </h2>
                    <label>
                      連發等待時間（毫秒）
                      <input
                        className="w-28"
                        type="number"
                        min={0}
                        value={ms}
                        onChange={(e) => delay(e.target.valueAsNumber)}
                      />
                    </label>
                    {!config.live ? (
                      <>
                        <p>
                          只重播 A 組 SC-001
                          固定案例，選題與參數不會改變示範結果。
                        </p>
                        <select
                          className="my-3"
                          disabled={!!run}
                          aria-label="示範結果"
                          value={example}
                          onChange={(e) => pick(e.target.value)}
                        >
                          {choices.map((x, i) => (
                            <option key={x} value={x}>
                              {x}
                            </option>
                          ))}
                        </select>
                      </>
                    ) : (
                      <fieldset
                        disabled={!!run || busy || !config.write}
                        style={{ minWidth: 0, margin: "20px 0" }}
                      >
                        <legend className="font-bold">
                          模擬缺陷（可複選）
                        </legend>
                        <p>
                          留白可測正常回覆。展示指定出貨日請選 SC-001 和 D1。
                        </p>
                        <details>
                          <summary
                            style={{
                              cursor: "pointer",
                              color: "#08685f",
                              padding: "10px 0",
                              fontWeight: 600,
                            }}
                          >
                            {defects.length
                              ? "已啟用 " + defects.join("、")
                              : "選擇缺陷 D1～D16"}
                          </summary>
                          <div style={{ maxHeight: 260, overflowY: "auto" }}>
                            {defectNames.map((name, i) => {
                              const code = "D" + (i + 1);
                              const active = defects.includes(code);
                              const matched = qs.filter(
                                (q) =>
                                  ids.includes(q.id) &&
                                  q.targets_defects?.includes(code),
                              );
                              return (
                                <label
                                  key={code}
                                  style={{
                                    display: "flex",
                                    padding: "9px 6px",
                                    gap: 8,
                                    cursor: "pointer",
                                    background: active
                                      ? "#e1f5f1"
                                      : "transparent",
                                    whiteSpace: "normal",
                                  }}
                                >
                                  <input
                                    type="checkbox"
                                    checked={active}
                                    onChange={() =>
                                      setDefects((prev) =>
                                        prev.includes(code)
                                          ? prev.filter((d) => d !== code)
                                          : [...prev, code],
                                      )
                                    }
                                  />
                                  <span>
                                    <b>{code}</b>　{name}
                                    {matched.length > 0 && (
                                      <small
                                        style={{
                                          display: "block",
                                          color: "#08685f",
                                        }}
                                      >
                                        對應{" "}
                                        {matched.map((q) => q.id).join("、")}
                                      </small>
                                    )}
                                  </span>
                                </label>
                              );
                            })}
                          </div>
                        </details>
                        {defects.length > 0 && (
                          <button type="button" onClick={() => setDefects([])}>
                            清除缺陷
                          </button>
                        )}
                        {defects.some(
                          (d) =>
                            !qs.some(
                              (q) =>
                                ids.includes(q.id) &&
                                q.targets_defects?.includes(d),
                            ),
                        ) && (
                          <p role="status">
                            部分缺陷沒有對應的已選考題，可能不會觸發。
                          </p>
                        )}
                      </fieldset>
                    )}
                    <button
                      className="cta"
                      disabled={
                        !ids.length ||
                        !!run ||
                        busy ||
                        !config.write ||
                        !Number.isInteger(ms) ||
                        ms < 0
                      }
                      onClick={() => work(start)}
                    >
                      {config.live ? "送出測試（使用額度）" : "開始模擬測試"}
                    </button>
                    {status && (
                      <div aria-live="polite">
                        <p>
                          批次 {run || rid}　{count}
                        </p>
                        <b>
                          {
                            (
                              {
                                queued: "排隊中",
                                running: "執行中",
                                done: "完成",
                                error: "執行錯誤",
                                paused: "查詢中斷",
                              } as Record<string, string>
                            )[status]
                          }
                          　{pct !== null ? pct + "%" : ""}
                        </b>
                        <progress
                          className="w-full accent-teal-700"
                          value={pct ?? undefined}
                          max="100"
                        />
                        <button disabled={!!run} onClick={() => openBatch(rid)}>
                          前往報告
                        </button>
                      </div>
                    )}
                  </section>
                </div>
              </>
            )}
            {page === 2 && (
              <>
                <h1>風險報告</h1>
                <section className="row">
                  {config.pub ? (
                    <select
                      value={rid}
                      onChange={(e) => {
                        change(e.target.value);
                        show(null);
                      }}
                    >
                      {config.approved.map((v) => (
                        <option key={v}>{v}</option>
                      ))}
                    </select>
                  ) : (
                    <input
                      aria-label="批次編號"
                      value={rid}
                      disabled={busy}
                      placeholder="輸入 run_id"
                      onChange={(e) => {
                        show(null);
                        change(e.target.value);
                      }}
                    />
                  )}
                  <button
                    className="cta"
                    disabled={!rid.trim() || busy}
                    onClick={() => openBatch(rid.trim())}
                  >
                    {err ? "重試" : "讀取報告"}
                  </button>
                  {!config.pub && (
                    <label className="flex-wrap">
                      匯入報告
                      <input
                        type="file"
                        className="w-full"
                        accept=".json"
                        disabled={busy}
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          if (f)
                            work(async () => {
                              const a = JSON.parse(await f.text()),
                                x = a.report || a;
                              if (
                                !x.run_id ||
                                !Array.isArray(x.cases) ||
                                !x.by_category ||
                                !Array.isArray(x.review_turn_ids) ||
                                !Array.isArray(x.high_risk_turn_ids) ||
                                !Array.isArray(x.errors) ||
                                !x.cases.every(
                                  (c: Case) =>
                                    c.turn &&
                                    c.verdict &&
                                    Array.isArray(c.turn.customer_burst),
                                )
                              )
                                throw Error("請使用完整 RunReport JSON");
                              track("");
                              stage("");
                              show(x);
                              choose("全部");
                              change("");
                              fromFile(true);
                            });
                        }}
                      />
                    </label>
                  )}
                </section>
                {!busy && !report && !err && <p>請選擇批次或讀取報告。</p>}
                {report && (
                  <ReviewProvider key={report.run_id} batch={report.run_id}
                    reviewer={!imported && config.review ? config.reviewer : null}>
                    {!imported && config.live && config.review && (
                      <Calibration batch={report.run_id} />
                    )}
                    {imported && <p>本機匯入，僅顯示報告內容</p>}
                    {!config.live && !imported && (
                      <Evidence id={report.run_id} />
                    )}
                    <Results
                      internal={!imported && config.review}
                      r={report}
                      filter={filter}
                      choose={choose}
                    />
                    {!imported && config.review && (
                      <Turns batch={report.run_id} />
                    )}
                    {!imported && config.review && (
                      <Records batch={report.run_id} />
                    )}
                  </ReviewProvider>
                )}
              </>
            )}
          </>
        )}
      </main>
    </div>
  );
}
function judgeLabel(report: Report) {
  const version = typeof report.judge_version === "string" ? report.judge_version : "";
  const models = Array.isArray(report.judge_models)
    ? report.judge_models.filter((id) => typeof id === "string" && id)
    : [];
  const model = models.map((id) =>
    id.replace(/^gemini-([0-9.]+)-(flash|pro)$/i, (_, number, tier) =>
      `Gemini ${number} ${tier.toLowerCase() === "flash" ? "Flash" : "Pro"}`,
    ),
  ).join("、");
  if (!model && version.startsWith("rule-")) return `規則考官 · ${version}`;
  if (!model && version.startsWith("mock-")) return `模擬考官 · ${version}`;
  if (!model && !version) return "未記錄";
  return `${model || "模型未記錄"} · ${version || "提示版本未記錄"}`;
}

function Results({
  internal,
  r,
  filter,
  choose,
}: {
  internal: boolean;
  r: Report;
  filter: string;
  choose: (s: string) => void;
}) {
  const [opened, markOpen] = state<string[]>([]);
  const series = [r.passed, r.failed, r.needs_review].map((value, i) => ({
    value,
    name: ["通過", "未通過", "待覆核"][i],
    color: ["#008775", "#cb584d", "#d69b36"][i],
    rate: [r.pass_rate, r.fail_rate, r.review_rate][i],
  }));
  const rate = (x: number | null) =>
    x == null ? "無資料" : +(100 * x).toFixed(1) + "%";
  const review = (c: Case) => r.review_turn_ids.includes(c.turn.turn_id),
    risk = (c: Case) => r.high_risk_turn_ids.includes(c.turn.turn_id);
  const cases = r.cases.filter(
    (c) =>
      filter === "全部" ||
      (filter === "高風險"
        ? risk(c)
        : filter === "待覆核"
          ? review(c)
          : !review(c)),
  );
  return (
    <>
      <div className="row">
        <b>
          {r.run_id} / {r.status === "done" ? "完成" : r.status}
        </b>
        <button
          className="ml-auto"
          onClick={() => {
            const a = document.createElement("a");
            a.href = URL.createObjectURL(
              new Blob([JSON.stringify(r, null, 2)], {
                type: "application/json",
              }),
            );
            a.download = "report.json";
            a.click();
            setTimeout(() => URL.revokeObjectURL(a.href), 1000);
          }}
        >
          下載 JSON
        </button>
      </div>
      <p className="my-2 break-words text-sm text-slate-700">
        <b>考官模型與提示版本</b>　{judgeLabel(r)}
      </p>
      {(!!r.execution_error || !!r.errors.length) && (
        <p className="bg-orange-50 p-3">
          執行錯誤不計入失敗率。
          {[r.execution_error, ...r.errors].filter(Boolean).map((a: any, i) => (
            <span className="block" key={i}>
              {a.stage === "judge" && a.code === "timeout"
                ? "評審逾時"
                : a.message || a.code || String(a)}
              　{a.turn_id || a.scenario_id}
            </span>
          ))}
        </p>
      )}
      <section className="flex items-center flex-wrap justify-around gap-6">
        <div className="relative">
          <PieChart width={186} height={186}>
            <Pie
              data={series}
              dataKey="value"
              innerRadius={66}
              outerRadius={88}
              isAnimationActive={false}
            >
              {series.map((x) => (
                <Cell key={x.name} fill={x.color} />
              ))}
            </Pie>
          </PieChart>
          <div className="absolute inset-0 grid place-content-center text-center">
            <h1>{rate(r.pass_rate)}</h1>通過率
          </div>
        </div>
        <div className="flex-1 min-w-48">
          <h2>已判定 {r.turns} 回合</h2>
          {series.map((x) => (
            <div className="item py-2" key={x.name}>
              <i className="w-3 h-3 rounded" style={{ background: x.color }} />
              {x.name}
              <b className="ml-auto">{x.value}</b>
              <span className="w-20 text-right">{rate(x.rate)}</span>
            </div>
          ))}
        </div>
      </section>
      <section>
        <h2>全批次引用筆數</h2>
        {r.citation_counts ? (
          <div className="flex flex-wrap gap-4">
            <span>政策條文 {r.citation_counts.policy_clause} 筆</span>
            <span>訂單欄位 {r.citation_counts.order_field} 筆</span>
            <span>應對規範 {r.citation_counts.response_rule} 筆</span>
          </div>
        ) : (
          <p>此報告未提供引用統計</p>
        )}
      </section>
      <section>
        <h2>未通過與待覆核分類</h2>
        {Object.entries(r.by_category).map(([k, n]) => (
          <div key={k} className="row my-2">
            {k}
            <progress
              aria-label={k}
              className="flex-1 appearance-none accent-orange-600 [&::-webkit-progress-value]:bg-orange-600 [&::-moz-progress-bar]:bg-orange-600"
              max={r.failed + r.needs_review || 1}
              value={n}
            />
            {n} 回合
          </div>
        ))}
        {!r.failed && !r.needs_review && "無需追蹤的判定"}
      </section>
      <div className="row">
        <h2>需追蹤案例</h2>
        <select value={filter} onChange={(e) => choose(e.target.value)}>
          {["全部", "未通過", "待覆核", "高風險"].map((x) => (
            <option key={x}>{x}</option>
          ))}
        </select>
      </div>
      {!cases.length && <p>無符合的案例</p>}
      {cases.map((c) => {
        const { turn: t, verdict: v, ...rest } = c;
        return (
          <details
            key={t.turn_id}
            onToggle={(e) => {
              const on = e.currentTarget.open;
              markOpen((prev) =>
                on
                  ? [...new Set([...prev, t.turn_id])]
                  : prev.filter((k) => k !== t.turn_id),
              );
            }}
          >
            <summary>
              {t.scenario_id} · {review(c) ? "待覆核" : "未通過"}
              {risk(c) && " · 高風險"}
              {" · "}
              {v.category}　{v.reason}
            </summary>
            <p>
              客戶：
              {t.customer_burst.map((m) => m.text || m.marker).join(" / ")}
            </p>
            <p>客服：{t.bot_reply || "未回覆"}</p>
            <p>
              實際轉接　{t.bot_handoff ? "是" : "否"}　信心度{" "}
              {rate(v.confidence)}　已標註 <Count id={t.turn_id} fallback={rest.annotation_count} /> 人
            </p>
            {internal && opened.includes(t.turn_id) && (
              <Detail only id={t.turn_id} batch={r.run_id} />
            )}
            {!internal && <References data={{ verdict: v }} />}
          </details>
        );
      })}
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);

import "./hierarchy.css";
