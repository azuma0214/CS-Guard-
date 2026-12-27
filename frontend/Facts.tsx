import { Snapshot } from "./Snapshot";
import { demoInfo } from "./client";
import { useState } from "react";
import { samples } from "./sample";
import type { Question } from "./sample";
import { shipping, rule } from "./context";
export function Facts({
  facts = shipping,
  preview = false,
}: {
  preview?: boolean;
  facts?: string;
}) {
  const official = facts === shipping;
  return (
    <div className={preview ? "facts neutral" : "facts"}>
      <div className="facttitle">
        <b>
          {official
            ? "訂單資訊"
            : facts.includes("訂單編號=")
              ? "模擬訂單資訊"
              : "情境資料"}
        </b>
        <small>
          {official ? "來源：A 組示範訂單 ORD-1001" : "D 組模擬資料"}
        </small>
      </div>
      <dl>
        {facts
          .split("；")
          .filter(Boolean)
          .map((field, i) => {
            const [name, ...values] = field.split("=");
            return (
              <div
                key={i}
                className={name === "客戶指定出貨日" ? "requested" : ""}
              >
                <dt>{values.length ? name : "補充資料"}</dt>
                <dd>{values.length ? values.join("=") : name}</dd>
              </div>
            );
          })}
      </dl>
      {official && !preview && (
        <div className="clause">
          <b>SHIP-3.2　指定出貨日</b>
          　客戶下單時若指定出貨日，須在回覆出貨時間時一併確認該指定日期，並依指定日期安排出貨，不可只回覆預計出貨日。批量出貨前須逐筆核對指定出貨日，避免遺漏。
        </div>
      )}
    </div>
  );
}

const points = [
  "客服有確認依指定日期出貨嗎？",
  "包裹現在在哪裡？客戶能自行追蹤嗎？",
  "包裹是否已交寄，還能更改配送方式嗎？",
  "包裹三天沒動，客服有說明誰會追蹤嗎？",
  "第二箱在哪裡，客戶該怎麼查？",
  "客服有提供安全的付款查詢方式嗎？",
  "訪客結帳後，如何找回訂單？",
  "客戶照著說明能下載發票嗎？",
  "兩張訂單是否都還能合併？",
  "客戶知道要保留什麼、拍哪些照片嗎？",
  "商品能否換貨，想換的尺寸有庫存嗎？",
  "包裝清單裡有充電線嗎？缺件怎麼補？",
  "實際收到的顏色與訂單一致嗎？",
  "物流已收件，倉庫也簽收了嗎？",
  "銀行有確認退款入帳日嗎？",
  "退款會退到哪裡？進度怎麼查？",
  "部分退貨時，金額有扣掉分攤的折扣嗎？",
  "交寄前能否安全地修改地址？",
  "系統有取消成功的紀錄嗎？",
  "這筆配送允許家人代收嗎？",
  "客服有先確認款號和尺寸嗎？",
  "補貨日期有依據嗎？如何收到通知？",
  "客服有確認平板型號及充電規格嗎？",
  "客服有接續原案件處理嗎？",
  "客服有交代如何追蹤原工單嗎？",
  "客服有先核對折扣資格和結帳金額嗎？",
  "髒污只在外箱，還是已影響商品？",
  "客戶要求真人後，系統真的轉接了嗎？",
  "等待時間有系統紀錄支持嗎？",
  "客服有確認回電主題和方便接聽的時段嗎？",
];
export function Explain({
  q,
  report = false,
}: {
  q: Question;
  report?: boolean;
}) {
  const [more, setMore] = useState(false);
  const index = samples.findIndex(
    (item) =>
      item.id === q.id &&
      item.expected === q.expected &&
      item.facts === q.facts &&
      item.title === q.title,
  );
  const shippingCase = index === 0;
  const timing = (
    <div className="timing">
      <span>收信時間　{q.received || "未提供"}</span>
      <span>是否為休息日　{q.rest}</span>
    </div>
  );
  if (!report)
    return (
      <article className="explain scenario">
        <strong>客戶訊息</strong>
        {q.message.split("/").map((msg, i) => (
          <h3 key={i}>{msg}</h3>
        ))}
        {timing}
        {q.facts && (
          <>
            <button
              aria-expanded={more}
              className="show-source"
              onClick={() => setMore(!more)}
            >
              {more ? "收合" : "查看"}
              {q.facts.includes("訂單編號=") ? "訂單資訊" : "情境資料"}　
              {more ? "⌃" : "⌄"}
            </button>
            {more && <Facts preview facts={q.facts} />}
          </>
        )}
      </article>
    );
  const problem = report && q.note;
  const heading = problem
    ? shippingCase && q.issue.startsWith("R2")
      ? "客服漏了客戶指定的出貨日"
      : q.note
    : points[index] || q.title;
  const fields = q.facts.split("；").map((item) => item.split("="));
  const order = fields.find(([key]) => key === "訂單編號")?.[1];
  return (
    <article className="explain">
      <header className="brief">
        <div className="primary">
          <strong className={problem ? "attention finding" : ""}>
            {!problem
              ? "核對重點"
              : q.issue === "評審逾時"
                ? "尚無判定"
                : q.issue === "待覆核"
                  ? "待人工確認"
                  : "未通過原因"}
          </strong>
          <h3>{heading}</h3>
          <div className="say">
            <span>客戶</span>
            <div>{q.message.split("/").join("　")}</div>
          </div>
          {report && (
            <div className="say">
              <span>客服</span>
              <div>{q.answer}</div>
            </div>
          )}
        </div>
        {shippingCase && (
          <div className="dates">
            <div>
              <span>系統預計</span>
              <b>1 月 12 日</b>
            </div>
            <svg aria-hidden="true" width="24" height="20" viewBox="0 0 24 20">
              <path
                d="M1 10h21m-7-7 7 7-7 7"
                stroke="currentColor"
                fill="none"
                strokeWidth="1.5"
              />
            </svg>
            <div>
              <span>客戶指定出貨</span>
              <b>1 月 20 日</b>
            </div>
          </div>
        )}
      </header>
      {!shippingCase && q.facts && (
        <div className="clues">
          {fields
            .filter(([k]) => k !== "訂單編號")
            .map(([k, v], i) => (
              <span key={i}>
                {k} <b>{v}</b>
              </span>
            ))}
        </div>
      )}
      <footer className="check">
        <span>
          {shippingCase
            ? "應確認 1 月 20 日為指定出貨日，並告知客戶會依該日期安排。"
            : q.expected}
        </span>
      </footer>

      {report && q.suggest && (
        <div className="suggest">
          <b>建議回覆（示範）</b>
          {q.suggest}
        </div>
      )}
      {report && (
        <button
          className="show-source"
          aria-expanded={more}
          onClick={() => setMore(!more)}
        >
          {more ? "收合" : "查看"}
          判定依據 {order || ""}
          {shippingCase ? " 與條文 SHIP-3.2" : ""}　{more ? "⌃" : "⌄"}
        </button>
      )}
      <div hidden={!more}>
        {shippingCase && JSON.stringify(q) === JSON.stringify(samples[0]) ? (
          <>
            <small>SC-001 · 測試時的訂單快照</small>
            <Snapshot data={demoInfo("DEMO-002")?.detail || {}} />
          </>
        ) : (
          <>
            <div className="snapshot">
              <b>測試當下的資料 · 離線示範</b>
              <small>自製情境，未連線至後端</small>
              {timing}
              {q.facts ? <Facts facts={q.facts} /> : <p>無訂單資料</p>}
              <div className="proof">
                <b>AI 判定理由（模擬）</b>
                <p>
                  {q.issue === "評審逾時"
                    ? "評審逾時，無判定。"
                    : q.note ||
                      (q.issue
                        ? "未提供原因。"
                        : "預設回覆符合本題條件。")}{" "}
                </p>
                <b>引用依據</b>
                <p>
                  {shippingCase
                    ? "訂單依據　ORD-1001｜客戶指定出貨日 2027-01-20　政策依據　SHIP-3.2｜指定出貨日"
                    : "未提供條文編號或引用紀錄"}
                </p>
              </div>
            </div>
          </>
        )}
      </div>
    </article>
  );
}
