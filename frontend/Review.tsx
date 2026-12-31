import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { api } from "./client";

const categories: Record<string, string> = {
  N: "正常",
  R1: "意圖誤判",
  R2: "遺漏訂單條件",
  R3: "該轉真人未轉",
  R4: "安撫不足",
  R5: "回答僵化",
  R6: "連發訊息處理錯誤",
  R7: "違反政策",
  R8: "越界回覆",
  R9: "複合需求漏答",
  R10: "過度轉接",
};
type Entry = {
  turn_id: string;
  category: string;
  note: string;
  annotator: string;
};
type State = {
  reviewer: string | null;
  entries: Entry[] | null;
  error: string;
  refresh: () => void;
  revision: number;
  busy: boolean;
  save: (entry: Omit<Entry, "annotator">) => Promise<void>;
};
const Context = createContext<State | null>(null);
export const useReview = () => useContext(Context);

export function ReviewProvider({
  batch,
  reviewer,
  children,
}: {
  batch: string;
  reviewer: string | null;
  children: ReactNode;
}) {
  const [entries, setEntries] = useState<Entry[] | null>(null);
  const [error, setError] = useState("");
  const [revision, bump] = useState(0);
  const [attempt, retry] = useState(0);
  const [busy, setBusy] = useState(false);
  const locked = useRef(false);

  useEffect(() => {
    if (!reviewer) return;
    const c = new AbortController();
    setError("");
    setEntries(null);
    async function load() {
      const rows: Entry[] = [];
      while (!c.signal.aborted) {
        const path =
          "/runs/" +
          encodeURIComponent(batch) +
          "/annotations?limit=100&offset=" +
          rows.length;
        const { data } = await api(path, "GET", undefined, undefined, c.signal);
        rows.push(...data.items);
        if (rows.length >= data.total) break;
        if (!data.items.length) throw Error("標註清單已變動，請重讀");
      }
      if (!c.signal.aborted) setEntries(rows);
    }
    load().catch((e) => {
      if (!c.signal.aborted) setError(e.message);
    });
    return () => c.abort();
  }, [batch, reviewer, attempt]);

  async function save(entry: Omit<Entry, "annotator">) {
    if (!reviewer || !entries || locked.current) throw Error("目前無法送出");
    locked.current = true;
    setBusy(true);
    try {
      const { data } = await api("/annotations", "POST", entry);
      if (data.ok !== true) throw Error("未收到儲存確認");
      setEntries([
        ...entries.filter(
          (x) => x.turn_id !== entry.turn_id || x.annotator !== reviewer,
        ),
        { ...entry, annotator: reviewer },
      ]);
      bump((n) => n + 1);
    } finally {
      locked.current = false;
      setBusy(false);
    }
  }
  return (
    <Context.Provider
      value={{
        reviewer,
        entries,
        error,
        busy,
        save,
        revision,
        refresh: () => retry((n) => n + 1),
      }}
    >
      <div>{children}</div>
    </Context.Provider>
  );
}

type Metrics = {
  n: number;
  agreement: number | null;
  kappa: number | null;
};

export function Calibration({ batch }: { batch: string }) {
  const revision = useReview()?.revision;
  const [attempt, retry] = useState(0);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setMetrics(null);
    setFailed(false);
    const path = "/runs/" + encodeURIComponent(batch) + "/calibration";
    api(path, "GET", undefined, undefined, signal)
      .then(({ data }) => {
        if (signal.aborted) return;
        if (
          !Number.isInteger(data.n) || data.n < 0 ||
          (data.agreement !== null && !Number.isFinite(data.agreement)) ||
          (data.kappa !== null && !Number.isFinite(data.kappa))
        ) {
          setFailed(true);
          return;
        }
        setMetrics(data);
      })
      .catch(() => {
        if (!signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, [batch, revision, attempt]);

  return (
    <section aria-label="覆核校準">
      <h2>覆核校準</h2>
      <p>本批次每回合只取第一位人工標註者的分類與 AI 比較。正式雙人盲標另行統計。</p>
      <div aria-live="polite">
        {failed ? (
          <p>
            校準統計讀取失敗。{" "}
            <button type="button" onClick={() => retry((n) => n + 1)}>重新讀取校準</button>
          </p>
        ) : metrics ? (
          <dl className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div>
              <dt>樣本數</dt>
              <dd>{metrics.n}</dd>
            </div>
            <div>
              <dt>一致率</dt>
              <dd>{metrics.agreement === null ? "無資料" :
                metrics.agreement.toLocaleString("zh-TW", { style: "percent", maximumFractionDigits: 1 })}</dd>
            </div>
            <div>
              <dt>Cohen’s κ</dt>
              <dd>{metrics.kappa === null ? "無資料" : metrics.kappa.toFixed(2)}</dd>
            </div>
          </dl>
        ) : (
          <p>讀取校準統計中…</p>
        )}
      </div>
    </section>
  );
}

export function Count({ id, fallback }: { id: string; fallback: number }) {
  const state = useReview();
  return (
    <>{state?.entries?.filter((x) => x.turn_id === id).length ?? fallback}</>
  );
}

export function Review({ id, ai }: { id: string; ai: string }) {
  const state = useReview();
  if (!state || !Object.hasOwn(categories, ai)) return null;
  if (!state.reviewer)
    return <p>目前僅供查看</p>;
  if (state.error)
    return (
      <p role="alert">
        {state.error} <button onClick={state.refresh}>重讀覆核</button>
      </p>
    );
  if (!state.entries) return <p>讀取覆核中…</p>;
  const saved = state.entries.find(
    (x) => x.turn_id === id && x.annotator === state.reviewer,
  );
  return (
    <Form
      key={JSON.stringify(saved)}
      state={state}
      id={id}
      ai={ai}
      saved={saved}
    />
  );
}

function Form({
  state,
  id,
  ai,
  saved,
}: {
  state: State;
  id: string;
  ai: string;
  saved?: Entry;
}) {
  const [choice, select] = useState<"agree" | "change" | null>(null);
  const [other, change] = useState("");
  const [note, write] = useState(saved?.note ?? "");
  const [error, warn] = useState("");
  const category = choice === "agree" ? ai : other;
  async function submit() {
    warn("");
    try {
      await state.save({ turn_id: id, category, note: note.trim() });
      select(null);
    } catch (e) {
      warn((e as Error).message);
    }
  }
  return (
    <fieldset disabled={state.busy} className="mt-4 border-t pt-3">
      <legend className="font-semibold">
        人工覆核 · AI 分類 {ai} {categories[ai]}
      </legend>
      <p role="status">
        {saved
          ? "已儲存 · " +
            (saved.category === ai ? "同意" : "推翻") +
            " · " +
            saved.category +
            " " +
            categories[saved.category]
          : "尚未覆核"}
        　{state.reviewer}
      </p>
      {saved?.note && <p>{saved.note}</p>}
      <div className="row">
        <button
          type="button"
          aria-pressed={choice === "agree"}
          className={choice === "agree" ? "cta" : ""}
          onClick={() => select("agree")}
        >
          同意
        </button>
        <button
          type="button"
          aria-pressed={choice === "change"}
          className={choice === "change" ? "cta" : ""}
          onClick={() => select("change")}
        >
          推翻
        </button>
        {choice === "change" && (
          <select
            aria-label="改判分類"
            value={other}
            onChange={(e) => change(e.target.value)}
          >
            <option value="">請選擇改判分類</option>
            {Object.entries(categories)
              .filter(([k]) => k !== ai)
              .map(([k, name]) => (
                <option key={k} value={k}>
                  {k} {name}
                </option>
              ))}
          </select>
        )}
      </div>
      {choice && (
        <>
          <textarea
            className="w-full my-3"
            aria-label="覆核備註"
            placeholder="覆核備註（選填）"
            maxLength={1000}
            value={note}
            onChange={(e) => write(e.target.value)}
          />
          <div className="row">
            <button
              type="button"
              className="cta"
              disabled={
                !category ||
                (category === saved?.category && note.trim() === saved.note)
              }
              onClick={submit}
            >
              {state.busy ? "儲存中…" : saved ? "更新覆核" : "儲存覆核"}
            </button>
            <small>只記錄人工分類，保留 AI 原判。</small>
          </div>
        </>
      )}
      {error && <p role="alert">{error}　請先核對人工標註紀錄再重送。</p>}
    </fieldset>
  );
}
