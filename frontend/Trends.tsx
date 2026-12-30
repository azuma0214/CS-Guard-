import { useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "./client";

const calendar = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Taipei" });
const day = (d: Date) => calendar.format(d);
function range(preset: string) {
  const end = day(new Date());
  const d = new Date(end);
  if (preset === "3m") d.setUTCMonth(d.getUTCMonth() - 2, 1);
  else d.setUTCDate(d.getUTCDate() - Number(preset) + 1);
  return [day(d), end];
}
type Report = {
  run_id: string;
  turns: number;
  passed: number;
  failed: number;
  needs_review: number;
  high_risk_turn_ids: string[];
  by_category: Record<string, number>;
  judge_models?: string[];
  judge_version?: string | null;
};
type Row = {
  id: string;
  date: string;
  judge: string;
  turns: number;
  passed: number;
  failed: number;
  review: number;
  high: number;
  categories: Record<string, number>;
};
const codes = Array.from({ length: 10 }, (_, i) => "R" + (i + 1)).concat(
  "其他",
);
const colors = [
  "#236493",
  "#ce5a36",
  "#178379",
  "#8860a0",
  "#c18a21",
  "#375083",
  "#a54768",
  "#46833d",
  "#8b5837",
  "#65778c",
  "#919da1",
];
function summarize(r: Report, date: string): Row {
  const version = r.judge_version || "";
  const model =
    r.judge_models?.join("、") ||
    (version.startsWith("rule-")
      ? "規則考官"
      : version.startsWith("mock-")
        ? "模擬考官"
        : "未記錄");
  const categories: Record<string, number> = {};
  for (const [label, n] of Object.entries(r.by_category)) {
    const code = label.match(/^R(?:10|[1-9])\b/)?.[0] || "其他";
    categories[code] = (categories[code] || 0) + n;
  }
  return {
    id: r.run_id,
    date,
    judge: [model, version].filter(Boolean).join(" · "),
    turns: r.turns,
    passed: r.passed,
    failed: r.failed,
    review: r.needs_review,
    high: r.high_risk_turn_ids.length,
    categories,
  };
}

async function loadRange(start: string, end: string, signal: AbortSignal) {
  const get = async (path: string) =>
    (await api(path, "GET", undefined, undefined, signal)).data;
  const ids = new Map<string, string>();
  let offset = 0;
  do {
    signal.throwIfAborted();
    const page = await get("/runs?status=done&limit=100&offset=" + offset);
    for (const item of page.items) {
      const date = day(new Date(item.created_at));
      if (item.status === "done" && date >= start && date <= end)
        ids.set(item.run_id, date);
    }
    offset += page.items.length;
    if (offset >= page.total) break;
    if (!page.items.length) throw Error("批次清單不完整，請重新整理");
  } while (true);
  const queue = ids.entries(),
    rows: Row[] = [];
  let missed = 0;
  async function worker() {
    for (const [id, date] of queue) {
      signal.throwIfAborted();
      try {
        const report = await get("/runs/" + encodeURIComponent(id) + "/report");
        if (report.run_id !== id || report.status !== "done")
          throw Error("批次不符");
        rows.push(summarize(report, date));
      } catch {
        signal.throwIfAborted();
        missed++;
      }
    }
  }
  await Promise.all([worker(), worker(), worker()]);
  return {
    rows: rows.sort(
      (a, b) => b.date.localeCompare(a.date) || a.id.localeCompare(b.id),
    ),
    missed,
  };
}

function aggregate(rows: Row[], start: string, end: string) {
  const groups = new Map<string, Row[]>();
  for (const row of rows) {
    const key = row.date.slice(0, 7);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(row);
  }
  const months = [];
  for (
    const d = new Date(start.slice(0, 7) + "-01");
    day(d) <= end;
    d.setUTCMonth(d.getUTCMonth() + 1)
  ) {
    const month = day(d).slice(0, 7),
      items = groups.get(month) || [];
    const sum = (key: "turns" | "passed" | "failed" | "review" | "high") =>
      items.reduce((s, r) => s + r[key], 0);
    const turns = sum("turns");
    const rate = (n: number) =>
      turns ? Math.round((n * 1000) / turns) / 10 : null;
    const counts: Record<string, number> = {};
    for (const code of codes)
      counts[code] = items.reduce((s, r) => s + (r.categories[code] || 0), 0);
    months.push({
      month,
      items,
      turns,
      pass: rate(sum("passed")),
      fail: rate(sum("failed")),
      review: rate(sum("review")),
      high: sum("high"),
      counts,
    });
  }
  return months;
}
const pct = (n: number | null) => (n == null ? "—" : n + "%");
export function Trends({ onOpen }: { onOpen: (id: string) => void }) {
  const [preset, setPreset] = useState("3m");
  const [[start, end], dates] = useState(() => range("3m"));
  const [judge, filter] = useState("");
  const [selected, select] = useState("");
  const [revision, refresh] = useState(0);
  const [result, set] = useState<Awaited<ReturnType<typeof loadRange>>>();
  const [error, warn] = useState("");
  const valid =
    start && end && start <= end && start.length === 10 && end.length === 10;
  useEffect(() => {
    const c = new AbortController();
    set(undefined);
    warn("");
    select("");
    filter("");
    if (valid)
      loadRange(start, end, c.signal)
        .then((x) => {
          if (!c.signal.aborted) set(x);
        })
        .catch((e) => {
          if (!c.signal.aborted) warn(e.message);
        });
    return () => c.abort();
  }, [start, end, revision, valid]);
  const rows = result?.rows || [];
  const months = valid && result
    ? aggregate(
        rows.filter((r) => !judge || r.judge === judge),
        start,
        end,
      )
    : [];
  const active = codes.filter((k) => months.some((x) => x.counts[k]));
  const chosen = months.find((x) => x.month === selected);
  return (
    <section aria-label="月度風險趨勢">
      <div className="row">
        <h2>月度風險趨勢</h2>
        <button className="ml-auto" onClick={() => refresh(revision + 1)}>
          更新統計
        </button>
      </div>
      <p className="text-slate-600">
        依台北時間的批次建立日統計，僅含已完成批次。各比率按判定回合數計算。
      </p>
      <div className="row my-4">
        <select
          aria-label="統計期間"
          value={preset}
          onChange={(e) => {
            const v = e.target.value;
            setPreset(v);
            if (v !== "custom") dates(range(v));
          }}
        >
          <option value="7">近 7 天</option>
          <option value="30">近 30 天</option>
          <option value="3m">近 3 個月（含本月）</option>
          <option value="custom">自訂日期</option>
        </select>
        <input
          aria-label="開始日期"
          type="date"
          value={start}
          onChange={(e) => {
            setPreset("custom");
            dates([e.target.value, end]);
          }}
        />
        至
        <input
          aria-label="結束日期"
          type="date"
          value={end}
          onChange={(e) => {
            setPreset("custom");
            dates([start, e.target.value]);
          }}
        />
        <select
          aria-label="考官與版本"
          value={judge}
          onChange={(e) => {
            filter(e.target.value);
            select("");
          }}
        >
          <option value="">全部考官與版本</option>
          {[...new Set(rows.map((r) => r.judge))].sort().map((j) => (
            <option key={j}>{j}</option>
          ))}
        </select>
      </div>
      {!valid ? (
        <p role="alert">請選擇有效日期，開始日不可晚於結束日。</p>
      ) : error ? (
        <p role="alert">{error}</p>
      ) : !result ? (
        <p role="status">正在彙整報告…</p>
      ) : (
        <>
          {result.missed > 0 && (
            <p role="alert" className="text-orange-800">
              有 {result.missed} 份報告未能讀取，統計不完整。請稍後更新統計。
            </p>
          )}
          {!rows.length ? (
            <p>{result.missed ? "暫無可用報告" : "此期間無已完成批次"}</p>
          ) : (
            <>
              <div className="grid gap-5 lg:grid-cols-2">
                <div className="min-w-0">
                  <b>回合比率</b>
                  <p className="text-sm">
                    <span className="text-teal-700">● 通過</span>　
                    <span className="text-red-700">● 未通過</span>
                  </p>
                  <ResponsiveContainer width="100%" height={185}>
                    <LineChart data={months}>
                      <CartesianGrid vertical={false} stroke="#e2e8f0" />
                      <XAxis dataKey="month" fontSize={11} />
                      <YAxis
                        width={45}
                        domain={[0, 100]}
                        unit="%"
                        fontSize={11}
                      />
                      <Tooltip />
                      <Line
                        dataKey="pass"
                        name="通過"
                        unit="%"
                        stroke="#007868"
                        strokeWidth={3}
                        isAnimationActive={false}
                      />
                      <Line
                        dataKey="fail"
                        name="未通過"
                        unit="%"
                        stroke="#c44b3e"
                        strokeWidth={3}
                        isAnimationActive={false}
                      />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
                <div className="min-w-0">
                  <b>未通過與待覆核分類（回合）</b>
                  <p>
                    {active.length
                      ? active.map((k) => (
                          <span key={k} className="mr-3">
                            <span style={{ color: colors[codes.indexOf(k)] }}>
                              ●
                            </span>{" "}
                            {k}
                          </span>
                        ))
                      : "期間內無風險分類"}
                  </p>
                  {!!active.length && (
                    <ResponsiveContainer width="100%" height={185}>
                      <BarChart data={months}>
                        <CartesianGrid vertical={false} stroke="#e2e8f0" />
                        <XAxis dataKey="month" fontSize={11} />
                        <YAxis allowDecimals={false} width={35} />
                        <Tooltip />
                        {active.map((k) => (
                          <Bar
                            key={k}
                            dataKey={"counts." + k}
                            name={k}
                            stackId="risk"
                            fill={colors[codes.indexOf(k)]}
                            maxBarSize={52}
                            isAnimationActive={false}
                          />
                        ))}
                      </BarChart>
                    </ResponsiveContainer>
                  )}
                </div>
              </div>
              <p>點選月份查看該月符合篩選條件的報告。</p>
              <div className="overflow-x-auto">
                <table className="w-full text-right whitespace-nowrap tabular-nums">
                  <thead>
                    <tr>
                      {[
                        "月份",
                        "批次",
                        "回合",
                        "通過率",
                        "未通過率",
                        "待覆核率",
                        "高風險回合",
                      ].map((h) => (
                        <th key={h} className="p-2">
                          {h}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {months.map((m) => (
                      <tr
                        key={m.month}
                        className={
                          selected === m.month ? "bg-teal-50" : "border-t"
                        }
                      >
                        <td className="p-2">
                          <button
                            disabled={!m.items.length}
                            aria-pressed={selected === m.month}
                            onClick={() =>
                              select(selected === m.month ? "" : m.month)
                            }
                          >
                            {m.month}
                          </button>
                        </td>
                        {!m.items.length ? (
                          <td
                            colSpan={6}
                            className="text-center text-slate-500"
                          >
                            無資料
                          </td>
                        ) : (
                          [
                            m.items.length,
                            m.turns,
                            pct(m.pass),
                            pct(m.fail),
                            pct(m.review),
                            m.high,
                          ].map((v, i) => (
                            <td key={i} className="p-2">
                              {v}
                            </td>
                          ))
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {chosen && (
                <div>
                  <h3 className="font-semibold mt-4">
                    {chosen.month} · {chosen.items.length} 份報告
                  </h3>
                  {chosen.items.map((r) => (
                    <div key={r.id} className="item">
                      <b>{r.id}</b>
                      {r.date}　{r.judge}　{r.turns} 回合
                      <button className="ml-auto" onClick={() => onOpen(r.id)}>
                        開啟報告
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
