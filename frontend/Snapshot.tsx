type Clause = { clause_id: string; title: string; text: string };
type Citation = { type: string; ref: string };
type Data = {
  context?: {
    order?: {
      order_id: string;
      status: string;
      items: string[];
      estimated_ship_date?: string;
      customer_requested_ship_date?: string;
      defect_claim: boolean;
      defective_qty: number;
    } | null;
    received_at?: string;
    off_hours?: boolean | null;
    clauses: Clause[];
  } | null;
  verdict?: { reason?: string; citations?: Citation[] } | null;
};

const fields: Record<string, string> = {
  order_id: "訂單編號",
  status: "訂單狀態",
  items: "訂購品項",
  estimated_ship_date: "系統預計出貨日",
  customer_requested_ship_date: "客戶指定出貨日",
  defect_claim: "瑕疵申報",
  defective_qty: "瑕疵件數",
};
export function References({ data }: { data: Data }) {
  const c = data.context,
    order = c?.order,
    refs = data.verdict?.citations || [];
  if (!refs.length) return <p>無引用紀錄</p>;
  return (
    <dl className="ref-list">
      {refs.map(({ type, ref }, i) => {
        const [id, key] = ref.split(".");
        const policy = type === "policy_clause",
          field = type === "order_field" && Object.hasOwn(fields, key);
        const value =
          field && id === order?.order_id
            ? order?.[key as keyof typeof order]
            : null;
        const shown = Array.isArray(value)
          ? value.join("、")
          : typeof value === "boolean"
            ? value
              ? "是"
              : "否"
            : value;
        const title = c?.clauses?.find((x) => x.clause_id === ref)?.title;
        return (
          <div key={i}>
            <dt>
              {policy ? "政策依據" : type === "order_field" ? "訂單依據"
                : type === "response_rule" ? "應對規範" : "其他依據"}
            </dt>
            <dd>
              {field ? id : ref}
              {field && (
                <>
                  　{fields[key]}
                  {shown != null && shown !== "" ? (
                    <strong>　{shown}</strong>
                  ) : c ? (
                    "　未提供"
                  ) : (
                    ""
                  )}
                </>
              )}
              {policy && title && <>　{title}</>}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}
export function Snapshot({ data }: { data: Data }) {
  const c = data.context;
  if (!c) return <div className="snapshot">無歷史資料</div>;
  const o = c.order,
    refs = data.verdict?.citations || [],
    used = new Set(
      refs.filter((r) => r.type === "policy_clause").map((r) => r.ref),
    );
  const clauses = c.clauses || [];
  return (
    <div className="snapshot">
      <h2>測試當下的資料</h2>
      <div className="timing">
        <span>收信時間　{c.received_at || "未提供"}</span>
        <span>
          是否為休息日　
          {c.off_hours == null ? "未記錄" : c.off_hours ? "休息日" : "非休息日"}
        </span>
      </div>
      {o ? (
        <div className="facts">
          <div className="facttitle">
            <b>訂單資訊 · {o.order_id}</b>
            <span>{o.status}</span>
          </div>
          <dl>
            <div>
              <dt>訂購品項</dt>
              <dd>{o.items?.join("、") || "未提供"}</dd>
            </div>
            <div>
              <dt>系統預計出貨日</dt>
              <dd>{o.estimated_ship_date || "未提供"}</dd>
            </div>
            <div className="requested">
              <dt>客戶指定出貨日</dt>
              <dd>{o.customer_requested_ship_date || "未指定"}</dd>
            </div>
          </dl>
        </div>
      ) : (
        <p>無訂單資料</p>
      )}
      <b>判定理由</b>
      <p>{data.verdict?.reason || "無判定理由"}</p>
      <b>引用依據</b>
      <References data={data} />
      {[true, false].map((actual) => {
        const items = clauses.filter((k) => used.has(k.clause_id) === actual);
        if (!items.length) return null;
        const content = (
          <>
            {" "}
            {items.map((k) => (
              <div className="clause" key={k.clause_id}>
                <strong>
                  {k.clause_id}　{k.title}
                </strong>
                <p>{k.text}</p>
              </div>
            ))}
          </>
        );
        return actual ? (
          <div className="used-policy" key="used">
            <b>實際引用條文（{items.length}）</b>
            {content}
          </div>
        ) : (
          <details key="other" className="other-policy">
            <summary>其他參考條文（{items.length}） · 未引用</summary>
            {content}
          </details>
        );
      })}
      {!clauses.length && <p>無條文資料</p>}
    </div>
  );
}
