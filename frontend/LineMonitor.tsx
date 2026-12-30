import { useEffect, useRef, useState } from "react";
import { api } from "./client";

type Mode = "off" | "D9" | "D1";
const modes = { off: "正常", D9: "D9 免運門檻", D1: "D1 指定出貨日" };
const labels = {
  pending: "評分中",
  pass: "通過",
  fail: "未通過",
  needs_review: "待人工確認",
};
const colors = {
  pending: "bg-sky-50 text-sky-900",
  pass: "bg-teal-50 text-teal-900",
  fail: "bg-red-50 text-red-800",
  needs_review: "bg-amber-50 text-amber-900",
};
type Row = {
  id: number;
  conversation: string;
  received_at: string;
  handoff: number;
  question: string;
  answer: string;
  verdict: keyof typeof labels;
  reason: string;
  category: string | null;
  secondary?: string[];
  citation: string | null;
  defect?: Mode;
  version: string;
  model?: string | null;
};
type Report = { items: Row[]; used: number; limit: number; defect?: Mode };

export function LineMonitor({ admin }: { admin: boolean }) {
  const [report, setReport] = useState<Report>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("");
  const [updated, setUpdated] = useState("");
  const request = useRef<AbortController>();
  async function load(mode?: Mode) {
    if (!mode && request.current) return;
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    if (mode) setBusy(true);
    try {
      const { data } = await api(
        mode ? "/line/settings" : "/line/reviews",
        mode ? "POST" : "GET",
        mode ? { defect: mode } : undefined,
        undefined,
        controller.signal,
      );
      if (controller.signal.aborted) return;
      setReport(data);
      if (mode) setFilter("");
      setUpdated(new Date().toLocaleTimeString("zh-TW", { hour12: false }));
      setError("");
    } catch (e) {
      if (!controller.signal.aborted) setError((e as Error).message);
    } finally {
      if (request.current === controller) {
        request.current = undefined;
        setBusy(false);
      }
    }
  }
  useEffect(() => {
    load();
    const id = setInterval(() => {
      if (!document.hidden) load();
    }, 3000);
    return () => {
      clearInterval(id);
      request.current?.abort();
      request.current = undefined;
    };
  }, []);
  const items = report?.items || [];
  const rows = items.filter((x) => !filter || x.conversation === filter);
  return (
    <>
      <div className="flex gap-3 flex-wrap items-center justify-between">
        <div>
          <h1>LINE 即時對話</h1>
          <p className="text-slate-600">
            最近 100 回合 · 不列入正式評估
          </p>
        </div>
        <div className="text-right">
          <strong>
            今日評分　{report ? report.used + " / " + report.limit : "—"}
          </strong>
          <div className="text-xs text-slate-600">台灣時間每日歸零</div>
        </div>
      </div>
      {error && (
        <p role="alert" className="text-red-800">
          更新失敗，請確認平台連線。{error}
        </p>
      )}
      {report && report.used >= report.limit && (
        <p className="bg-amber-50 text-amber-900 p-3">
          今日評分額度已用完。客服照常回覆，新回合標為待人工確認。
        </p>
      )}
      {admin && report?.defect && (
        <section>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2>展示設定</h2>
            <div className="flex flex-wrap gap-2">
              {(["off", "D9", "D1"] as Mode[]).map((m) => (
                <button
                  key={m}
                  disabled={busy}
                  aria-pressed={report.defect === m}
                  className={
                    report.defect === m ? "bg-[#21504d] text-white" : ""
                  }
                  onClick={() => {
                    if (
                      report.defect !== m &&
                      confirm(
                        "切換後會清空所有人的對話前文與等待中的訊息。歷史紀錄保留，確定切換？",
                      )
                    )
                      load(m);
                  }}
                >
                  {modes[m]}
                </button>
              ))}
            </div>
          </div>
          <p className="text-slate-600">
            先試「滿多少免運」，再試「ORD-1023
            什麼時候出貨」。切換設定後請重新提問。
          </p>
        </section>
      )}
      <div className="flex flex-wrap justify-between items-center gap-2 my-4">
        <select
          aria-label="篩選對話"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        >
          <option value="">全部對話</option>
          {Array.from(new Set(items.map((x) => x.conversation))).map((x) => (
            <option key={x}>{x}</option>
          ))}
        </select>
        <span className="text-slate-600 text-xs">
          {updated && "上次更新 " + updated}　每 3 秒更新
        </span>
      </div>
      {report && !rows.length && (
        <section>
          <h2>尚無對話紀錄</h2>
          <p>加入展示後，請從 LINE 傳送「滿多少免運」。通關碼不列入對話。</p>
        </section>
      )}
      {rows.map((r) => (
        <section key={r.id}>
          <div className="flex items-center flex-wrap gap-3">
            <strong>{r.conversation}</strong>
            <time className="text-slate-600">
              {r.received_at.slice(0, 19).replace("T", " ")} 台灣
            </time>
            {admin && r.defect && <span>{modes[r.defect]}</span>}
            <strong
              className={"ml-auto rounded-full py-1 px-3 " + colors[r.verdict]}
            >
              {r.category && r.category !== "N" ? r.category + " · " : ""}
              {labels[r.verdict]}
              {r.secondary?.length ? "（次要 " + r.secondary.join("、") + "）" : null}
            </strong>
          </div>
          <div className="grid md:grid-cols-2 gap-3 my-4">
            <div className="p-3 rounded-lg bg-slate-50">
              <strong>客人</strong>
              <p className="whitespace-pre-wrap break-words">{r.question}</p>
            </div>
            <div className="p-3 rounded-lg bg-teal-50">
              <strong>
                ShopBot · {r.handoff ? "已標記轉人工" : "未轉人工"}
              </strong>
              <p className="whitespace-pre-wrap break-words">
                {r.answer || "未回覆"}
              </p>
            </div>
          </div>
          <div className="border-t pt-3">
            <strong>判定依據　</strong>
            {r.reason || "評分中"}
          </div>
          <div className="text-xs text-slate-600 mt-2">
            {r.citation && "引用 " + r.citation + " · "}
            {r.model && r.model + " · "}
            {r.version}
          </div>
        </section>
      ))}
    </>
  );
}
