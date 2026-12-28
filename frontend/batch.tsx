import { Explain } from "./Facts";
import { useState as use, useEffect, Fragment } from "react";
import { samples, groups, riskLabels, outcome, Question as Q } from "./sample";
import "./batch.css";

type Batch = { id: string; time: string; rows: Q[] };
const kinds = ["通過", "未通過", "待覆核", "執行異常"];
function badge(s: string) {
  return <span className={"pill k" + kinds.indexOf(s)}>{s}</span>;
}
function metrics(values: (string | number)[], labels: string[]) {
  return (
    <div className="metrics">
      {values.map((v, i) => (
        <div key={i}>
          <small>{labels[i]}</small>
          <strong>{v}</strong>
        </div>
      ))}
    </div>
  );
}
function save(b: Batch) {
  downloadJSON(b.id, {
    ...b,
    demo: true,
    rows: b.rows.map((q) => ({ ...q, result: outcome(q) })),
  });
}
export function downloadJSON(id: string, data: unknown) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], { type: "application/json;charset=utf-8" }),
  );
  link.download = id + ".json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
export function BatchDemo({
  page,
  go,
  running,
}: {
  running: (b: boolean) => void;
  page: number;
  go: (p: number) => void;
}) {
  const [bank, setBank] = use(samples),
    [sel, set] = use<string[]>([]),
    [search, find] = use(""),
    [group, filter] = use(""),
    [channel, ch] = use(""),
    [index, pg] = use(0),
    [detail, expand] = use(""),
    [draft, edit] = use<Q | null>(null),
    [history, record] = use<Batch[]>([]),
    [report, show] = use<Batch | null>(null),
    [run, start] = use<Batch | null>(null),
    [pos, step] = use(0),
    [speed, delay] = use(450),
    [kind, choose] = use("全部"),
    [issue, select] = use("");
  const list = bank.filter(
    (q) =>
      (!group || q.group === group) &&
      (!channel || q.channel === channel) &&
      [q.id, q.title, q.group, q.message]
        .join(" ")
        .toLowerCase()
        .includes(search.trim().toLowerCase()),
  );
  const chosen = bank.filter((q) => sel.includes(q.id)),
    pages = Math.max(1, Math.ceil(list.length / 10)),
    idx = Math.min(index, pages - 1);
  useEffect(() => {
    running(!!run);
  }, [run]);
  const open = (b: Batch) => {
    show(b);
    choose("全部");
    select("");
    go(2);
    window.scrollTo(0, 0);
  };
  useEffect(() => {
    if (!run) return;
    const t = setTimeout(() => {
      if (pos + 1 >= run.rows.length) {
        record((h) => [run, ...h]);
        start(null);
        open(run);
      } else step(pos + 1);
    }, speed);
    return () => clearTimeout(t);
  }, [pos, run, speed]);
  const counts = kinds.map(
      (k) => report?.rows.filter((q) => outcome(q) === k).length || 0,
    ),
    valid = counts[0] + counts[1] + counts[2];
  const risks = [
    ...new Set(
      report?.rows
        .filter((q) => riskLabels.includes(q.issue))
        .map((q) => q.issue),
    ),
  ]
    .map((name) => ({
      name,
      n: report!.rows.filter((q) => q.issue === name).length,
    }))
    .sort((a, b) => b.n - a.n);
  const cases = (report?.rows || [])
    .filter(
      (q) =>
        (kind === "全部" || outcome(q) === kind) &&
        (!issue || q.issue === issue),
    )
    .sort((a, b) => Number(!a.issue) - Number(!b.issue));
  const nextId = "LOCAL-" + (bank.length + 1);
  return (
    <div className="batch" data-page={page}>
      <div className="line heading">
        <h1>{["考題管理", "測試執行", "風險報告", "歷史紀錄"][page]}</h1>
        {page === 0 && (
          <>
            <button
              onClick={() =>
                edit({
                  ...samples[0],
                  received: "",
                  rest: "未記錄",
                  id: nextId,
                  title: "",
                  message: "",
                  expected: "",
                  facts: "",
                  note: "",
                  suggest: "",
                  answer: "",
                  issue: "",
                })
              }
            >
              ＋ 新增考題
            </button>
            <button
              className="cta"
              disabled={!sel.length || !!draft || !!run}
              onClick={() => go(1)}
            >
              設定測試（{sel.length}）
            </button>
          </>
        )}
        {page === 2 && report && (
          <button onClick={() => save(report)}>下載模擬 JSON</button>
        )}
      </div>
      {run && page !== 1 && (
        <button onClick={() => go(1)}>
          模擬進行中 · {pos} / {run.rows.length}　查看進度
        </button>
      )}
      {page === 0 && (
        <>
          <div className="statsline">
            從 {bank.length}{" "}
            道情境題中勾選要測試的項目，點選題名可查看客戶訊息。
          </div>
          {draft && (
            <section>
              <h2>{draft.id} · 情境設定</h2>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (
                    !draft.title.trim() ||
                    !draft.expected.trim() ||
                    !draft.answer.trim() ||
                    !draft.message.trim()
                  )
                    return;
                  const row = {
                    ...draft,
                    answer: draft.answer.trim(),
                  };
                  setBank(
                    bank.some((q) => q.id === row.id)
                      ? bank.map((q) => (q.id === row.id ? row : q))
                      : [row, ...bank],
                  );
                  edit(null);
                  pg(0);
                  find("");
                  ch("");
                  filter("");
                }}
              >
                {(["title", "message", "facts", "received"] as const).map(
                  (key, i) => (
                    <label key={key}>
                      {
                        [
                          "情境名稱",
                          "客戶訊息（以 / 分段）",
                          "訂單或情境資料（欄位=值；欄位=值）",
                          "收信時間（含時區，未提供可留空）",
                        ][i]
                      }
                      <input
                        required={i < 2}
                        value={draft[key]}
                        onChange={(e) =>
                          edit({ ...draft, [key]: e.target.value })
                        }
                      />
                    </label>
                  ),
                )}
                <div className="line">
                  {(["group", "channel", "rest"] as const).map((key, i) => (
                    <label key={key}>
                      {["分類", "通道", "是否為休息日"][i]}
                      <select
                        value={draft[key]}
                        onChange={(e) =>
                          edit({ ...draft, [key]: e.target.value })
                        }
                      >
                        {[
                          groups,
                          ["Chat", "Email", "Form"],
                          ["未記錄", "休息日", "非休息日"],
                        ][i].map((v) => (
                          <option key={v}>{v}</option>
                        ))}
                      </select>
                    </label>
                  ))}
                </div>
                <details className="advanced">
                  <summary>進階判定設定</summary>
                  <p>僅用於模擬重播，修改情境後請同步檢查預設回覆及判定。</p>
                  {(["expected", "answer", "note", "suggest"] as const).map(
                    (key, i) => (
                      <label key={key}>
                        {["核對重點", "模擬回覆", "判定說明", "建議回覆"][i]}
                        <textarea
                          rows={2}
                          required={i < 2}
                          value={draft[key]}
                          onInvalid={(e) => {
                            e.currentTarget.closest("details")!.open = true;
                          }}
                          onChange={(e) =>
                            edit({ ...draft, [key]: e.target.value })
                          }
                        />
                      </label>
                    ),
                  )}
                  <label>
                    預設結果
                    <select
                      value={draft.issue}
                      onChange={(e) =>
                        edit({ ...draft, issue: e.target.value })
                      }
                    >
                      {["", ...riskLabels, "待覆核", "評審逾時"].map((v) => (
                        <option key={v} value={v}>
                          {v || "通過"}
                        </option>
                      ))}
                    </select>
                  </label>
                </details>
                <div className="line">
                  <button type="button" onClick={() => edit(null)}>
                    取消
                  </button>
                  <button className="cta">儲存</button>
                </div>
              </form>
            </section>
          )}
          <section className="bank">
            <div className="line tools">
              <input
                type="search"
                aria-label="搜尋考題"
                placeholder="搜尋題號、情境或關鍵字"
                value={search}
                onChange={(e) => {
                  find(e.target.value);
                  pg(0);
                }}
              />
              <select
                aria-label="篩選分類"
                value={group}
                onChange={(e) => {
                  filter(e.target.value);
                  pg(0);
                }}
              >
                <option value="">全部分類</option>
                {groups.map((g) => (
                  <option key={g}>{g}</option>
                ))}
              </select>
              <select
                aria-label="篩選通道"
                value={channel}
                onChange={(e) => {
                  ch(e.target.value);
                  pg(0);
                }}
              >
                <option value="">全部通道</option>
                {["Chat", "Email", "Form"].map((g) => (
                  <option key={g}>{g}</option>
                ))}
              </select>
            </div>
            <div className="selection">
              <span aria-live="polite">
                符合 <b>{list.length}</b> 題　·　已選 <b>{sel.length}</b> 題
              </span>
              <button
                disabled={!list.length}
                onClick={() =>
                  set([...new Set([...sel, ...list.map((q) => q.id)])])
                }
              >
                全選篩選結果
              </button>
              <button disabled={!sel.length} onClick={() => set([])}>
                清除勾選
              </button>
            </div>

            <div
              className="wide"
              role="region"
              aria-label="題庫，可左右捲動"
              tabIndex={0}
            >
              <table>
                <thead>
                  <tr>
                    {[
                      "選取",
                      "情境名稱",
                      "題號",
                      "分類",
                      "通道",
                      "訊息數",
                      "操作",
                    ].map((h) => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {list.slice(idx * 10, idx * 10 + 10).map((q) => (
                    <Fragment key={q.id}>
                      <tr
                        className={
                          "question-row " + (sel.includes(q.id) ? "picked" : "")
                        }
                        onClick={(e) => {
                          if (
                            (e.target as HTMLElement).closest(
                              "button,input,label",
                            )
                          )
                            return;
                          expand(detail === q.id ? "" : q.id);
                        }}
                      >
                        <td>
                          <input
                            type="checkbox"
                            aria-label={q.id}
                            checked={sel.includes(q.id)}
                            onChange={(e) =>
                              set(
                                e.target.checked
                                  ? [...sel, q.id]
                                  : sel.filter((x) => x !== q.id),
                              )
                            }
                          />
                        </td>

                        <td>
                          <button
                            className="link disclosure"
                            aria-expanded={detail === q.id}
                            onClick={() => expand(detail === q.id ? "" : q.id)}
                          >
                            <svg
                              aria-hidden="true"
                              width="16"
                              height="16"
                              viewBox="0 0 16 16"
                            >
                              <path
                                d="m6 3 5 5-5 5"
                                fill="none"
                                stroke="currentColor"
                                strokeWidth="1.7"
                              />
                            </svg>
                            {q.title}
                          </button>
                        </td>
                        <td>{q.id}</td>
                        <td>
                          <span className="mark">{q.group}</span>
                        </td>
                        <td>{q.channel}</td>
                        <td>{q.message.split("/").length}</td>
                        <td style={{ minWidth: 186, whiteSpace: "nowrap" }}>
                          <button
                            type="button"
                            className="link"
                            title={q.id + ".json"}
                            onClick={() => downloadJSON(q.id, q)}
                          >
                            下載 JSON
                          </button>{" "}
                          <button
                            className="link icon-action"
                            title="編輯"
                            aria-label="編輯"
                            disabled={!!draft}
                            onClick={() => {
                              edit(q);
                              window.scrollTo(0, 0);
                            }}
                          >
                            <svg
                              aria-hidden="true"
                              width="18"
                              height="18"
                              viewBox="0 0 24 24"
                              stroke="currentColor"
                              strokeWidth="1.8"
                              fill="none"
                            >
                              <path d="m4 16 13-13 4 4-13 13-5 1zM14 6l4 4" />
                            </svg>
                          </button>{" "}
                          <button
                            className="link icon-action"
                            title="複製"
                            aria-label="複製"
                            disabled={!!draft}
                            onClick={() => {
                              edit({
                                ...q,
                                id: nextId,
                                title: q.title + " 副本",
                              });
                              window.scrollTo(0, 0);
                            }}
                          >
                            <svg
                              aria-hidden="true"
                              width="18"
                              height="18"
                              viewBox="0 0 24 24"
                              stroke="currentColor"
                              strokeWidth="1.8"
                              fill="none"
                            >
                              <rect x="8" y="8" width="13" height="13" rx="2" />
                              <path d="M15 5V3H3v12h2" />
                            </svg>
                          </button>
                        </td>
                      </tr>
                      {detail === q.id && (
                        <tr>
                          <td colSpan={7}>
                            <Explain q={q} />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
            {!list.length && <p>沒有符合的考題，請調整搜尋或篩選條件。</p>}
            <div className="line">
              <small>共 {list.length} 題 · 每頁 10 題</small>
              <button disabled={!idx} onClick={() => pg(idx - 1)}>
                上一頁
              </button>
              {idx + 1} / {pages}
              <button disabled={idx >= pages - 1} onClick={() => pg(idx + 1)}>
                下一頁
              </button>
            </div>
          </section>
          <small>
            本機模擬題庫 · SC-001
            改寫自原始案例。重新整理將還原題庫並清除模擬紀錄。
          </small>
        </>
      )}
      {page === 1 && (
        <>
          <section className="run-header">
            <div className="line">
              <h2>
                {run
                  ? "正在模擬 · " + run.rows[pos].title
                  : "已選 " + chosen.length + " 題"}
              </h2>
              {!run && (
                <>
                  <button onClick={() => go(0)}>調整選題</button>
                  <select
                    aria-label="播放速度"
                    value={speed}
                    onChange={(e) => delay(+e.target.value)}
                  >
                    <option value={450}>快速播放</option>
                    <option value={1200}>一般速度</option>
                  </select>
                  <button
                    className="cta"
                    disabled={!chosen.length || !!draft}
                    onClick={() => {
                      step(0);
                      start({
                        id: "SIM-RUN-" + (history.length + 1),
                        time: new Date().toLocaleString("zh-TW"),
                        rows: structuredClone(chosen),
                      });
                    }}
                  >
                    開始模擬測試
                  </button>
                </>
              )}
              {run && <button onClick={() => start(null)}>取消模擬</button>}
            </div>
            {run && (
              <>
                <div className="progressLabel" role="status">
                  已處理 {Math.round((pos / run.rows.length) * 100)}%
                </div>
                <progress value={pos} max={run.rows.length} />
                {metrics(
                  [
                    pos + " / " + run.rows.length,
                    run.rows
                      .slice(0, pos)
                      .filter((q) => outcome(q) !== "執行異常").length,
                    run.rows
                      .slice(0, pos)
                      .filter((q) => outcome(q) === "執行異常").length,
                    run.rows.length - pos - 1,
                  ],
                  ["已處理", "完成判定", "執行異常", "等待中"],
                )}
              </>
            )}
            <p>離線重播預設結果，每題判定一次。播放速度只影響等待時間。</p>
          </section>
          <section>
            <h2>執行清單</h2>
            {!chosen.length && !run && (
              <p>尚未選題，請先按「調整選題」加入測試情境。</p>
            )}
            {(run?.rows || chosen)
              .map((q, i) => ({ q, i }))
              .sort((a, b) =>
                run
                  ? Number(b.i === pos) - Number(a.i === pos) ||
                    Number(a.i < pos) - Number(b.i < pos)
                  : 0,
              )
              .map(({ q, i }) => (
                <div
                  className={"entry " + (run && pos === i ? "current" : "")}
                  key={q.id}
                >
                  <small>{q.id}</small>
                  <b>{q.title}</b>
                  {q.channel}
                  {run ? (
                    badge(
                      i < pos
                        ? outcome(q) === "執行異常"
                          ? "執行異常"
                          : "完成"
                        : i === pos
                          ? "執行中"
                          : "等待中",
                    )
                  ) : (
                    <button
                      className="link"
                      onClick={() => set(sel.filter((x) => x !== q.id))}
                    >
                      移除
                    </button>
                  )}
                </div>
              ))}
          </section>
        </>
      )}
      {page === 2 &&
        (report ? (
          <>
            <p>
              {report.id}　·　{report.time}　·　共 {report.rows.length} 題
            </p>
            <div className="overview">
              <section className="metrics outcome">
                <h2>判定結果</h2>
                <div className="outcome-body">
                  <div
                    className="ring"
                    style={{
                      background: valid
                        ? "conic-gradient(#087c70 0 " +
                          (counts[0] / valid) * 100 +
                          "%,#ca4e3d 0 " +
                          ((counts[0] + counts[1]) / valid) * 100 +
                          "%,#d99625 0)"
                        : "#dce4e9",
                    }}
                  >
                    <div>
                      <strong>
                        {valid
                          ? +((counts[0] * 100) / valid).toFixed(1) + "%"
                          : "—"}
                      </strong>
                      通過率
                    </div>
                  </div>
                  <div className="legend" aria-label="依判定結果篩選">
                    {kinds.map((k, i) => (
                      <button
                        key={k}
                        aria-pressed={kind === k}
                        onClick={() => {
                          select("");
                          choose(kind === k ? "全部" : k);
                        }}
                      >
                        <i />
                        {k}
                        <b>{counts[i]}</b>
                      </button>
                    ))}
                  </div>
                </div>
                <small>{valid} 個有效判定，執行異常不計入通過率。</small>
              </section>
              <section className="dist">
                <h2>
                  風險分布 <small>選取分類可篩選下方明細</small>
                </h2>
                {risks.map((r) => (
                  <button
                    key={r.name}
                    className="bar"
                    aria-pressed={issue === r.name}
                    onClick={() => {
                      choose("全部");
                      select(issue === r.name ? "" : r.name);
                    }}
                  >
                    <span>{r.name}</span>
                    <i>
                      <em
                        style={{
                          width: (r.n / risks[0].n) * 100 + "%",
                          background: "#cc584f",
                        }}
                      />
                    </i>
                    {r.n} 筆
                  </button>
                ))}
                {!risks.length && (
                  <p>
                    {valid
                      ? "目前沒有已判定的風險類別。"
                      : "沒有可用的判定結果。"}
                  </p>
                )}
              </section>
            </div>
            <div className="line case-head">
              <h2>
                回合明細 <small>{cases.length} 筆</small>
              </h2>
              {issue && <button onClick={() => select("")}>{issue} ×</button>}
              <select
                aria-label="判定篩選"
                value={kind}
                onChange={(e) => {
                  choose(e.target.value);
                  select("");
                }}
              >
                {["全部", ...kinds].map((k) => (
                  <option key={k}>{k}</option>
                ))}
              </select>
            </div>
            {cases.map((q) => (
              <details key={report.id + q.id}>
                <summary>
                  {badge(outcome(q))}
                  <strong>{q.title}</strong>
                  <small>{q.id}</small>
                  <span className="why">
                    {q.issue === outcome(q) ? "" : q.issue}
                  </span>
                  <span aria-hidden="true" className="arrow">
                    ⌄
                  </span>
                </summary>
                <Explain q={q} report />
              </details>
            ))}
            {!cases.length && <p>沒有符合的回合。</p>}
          </>
        ) : (
          <section>
            尚無模擬報告。 <button onClick={() => go(0)}>前往選題</button>
          </section>
        ))}
      {page === 3 && (
        <section>
          <p>本次開啟期間完成的模擬批次，重新整理後清除。</p>
          {history.map((b) => (
            <div className="entry" key={b.id}>
              <b>{b.id}</b>
              {b.time}　{b.rows.length} 題
              <button onClick={() => open(b)}>查看報告</button>
            </div>
          ))}
          {!history.length && "尚無紀錄"}
        </section>
      )}
    </div>
  );
}
