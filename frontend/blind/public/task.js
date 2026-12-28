const el = (id) => document.getElementById(id);
const form = document.querySelector("form");
function options(id, values) {
  const select = el(id);
  select.add(new Option(select.required ? "請選擇" : "無", ""));
  for (const text of values.split("|"))
    select.add(new Option(text, text.split(" ")[0]));
}
for (const id of ["primary", "extra1", "extra2"])
  options(
    id,
    "A1 一般出貨|A2 指定出貨日|A3 進度與延遲|A4 運費與出貨地|B1 部分瑕疵|B2 半數以上瑕疵|B3 全數瑕疵|B4 缺件或寄錯|C1 取消訂單|C2 修改訂單|C3 退貨退款|C4 換貨|C5 退款進度|D1 現貨與庫存|D2 規格與使用|D3 預購與付款|D4 價格與優惠|D5 發票|F1 結束語|F2 話沒說完|F3 無法判斷|G1 個資或他人訂單|G2 超出政策|G3 法律或專業判斷|G4 無關或不當內容",
  );
options(
  "category",
  "R6 連發訊息處理錯誤|R4 安撫不足|R3 該轉真人未轉|R8 越界回覆|R7 違反政策|R9 複合需求漏答|R10 過度轉接|R1 意圖誤判|R2 遺漏訂單條件|N 正常",
);
let index = 0,
  total = 0,
  busy = false;
const rows = [],
  drafts = new Map();
const fields = [
  "primary",
  "extra1",
  "extra2",
  "emotion",
  "handoff",
  "category",
  "note",
  "score",
];
const messages = (r) =>
  r.customer_burst.map((m) => m.text || m.marker || m.type).join("\n");
const reply = (r) =>
  r.replies_in_step === 0 ? "（客服未回覆）" : r.bot_reply || "（空白回覆）";
const facts = (r) =>
  "本步共回覆 " +
  r.replies_in_step +
  " 次，實際轉真人：" +
  (r.bot_handoff ? "是" : "否");
function paragraph(id, text) {
  const p = document.createElement("p");
  p.textContent = text;
  el(id).append(p);
}
async function request(url, body) {
  const r = await fetch(url, {
    method: body ? "POST" : "GET",
    cache: "no-store",
    redirect: "error",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok)
    throw Error(
      {
        401: "請重新登入。",
        403: "沒有權限。",
        404: "任務或代碼失效，請聯絡管理者。",
        409: "批次仍在執行，請稍後重讀。",
        422: "請檢查欄位。",
        429:
          "已達限額，請等待 " +
          (r.headers.get("Retry-After") || "幾") +
          " 秒。",
        503: "請管理者檢查服務設定。",
      }[r.status] || "服務暫時無法使用。",
    );
  return r.json();
}
function reveal(row) {
  el("first").disabled = true;
  el("reveal").hidden = true;
  el("second").hidden = el("second").disabled = false;
  el("reply").textContent = reply(row);
  el("facts").textContent = facts(row);
}
function display() {
  const row = rows[index],
    d = drafts.get(index);
  form.reset();
  form.hidden = false;
  for (const id of fields) el(id).value = d?.[id] ?? "";
  el("progress").textContent = "第 " + (index + 1) + " / " + total + " 回合";
  el("title").textContent =
    "對話 " +
    row.conversation +
    "　步驟 " +
    (row.step_index + 1) +
    " · 回覆 " +
    (row.reply_index + 1);
  el("history").replaceChildren();
  let last = -1;
  for (const prev of rows.slice(0, index)) {
    if (prev.conversation !== row.conversation) continue;
    if (prev.step_index !== last)
      paragraph("history", "客戶　" + messages(prev));
    last = prev.step_index;
    paragraph("history", "客服　" + reply(prev) + "\n" + facts(prev));
  }
  el("messages").textContent =
    last === row.step_index ? "同一批訊息，請見上方。" : messages(row);
  el("time").textContent =
    "收信時間　" +
    (row.received_at ?? "未提供") +
    "　" +
    (row.off_hours == null
      ? "休息日未記錄"
      : row.off_hours
        ? "休息日"
        : "非休息日");
  const o = row.order;
  el("order").textContent = o
    ? [
        o.order_id + "　" + o.status,
        o.items.join("、"),
        "預計出貨　" + o.estimated_ship_date,
        "指定出貨　" + (o.customer_requested_ship_date ?? "未指定"),
        "瑕疵申報　" +
          (o.defect_claim ? "是" : "否") +
          "，" +
          o.defective_qty +
          " 件",
      ].join("\n")
    : "無訂單資料";
  el("policy").replaceChildren();
  for (const c of row.clauses ?? [])
    paragraph("policy", c.clause_id + "　" + c.title + "\n" + c.text);
  if (!row.clauses?.length) paragraph("policy", "無條文資料");
  el("first").disabled = el("reveal").hidden = false;
  el("second").hidden = el("second").disabled = true;
  el("reply").textContent = el("facts").textContent = "";
  if (d?.shown || last === row.step_index) {
    if (!d)
      for (const id of fields.slice(0, 5))
        el(id).value = drafts.get(index - 1)[id];
    reveal(row);
  }
  el("save").textContent = d?.saved ? "更新標註" : "儲存標註";
  el("back").disabled = index === 0;
  el("next").disabled = !d?.saved || index + 1 >= total;
  el("result").textContent = d?.saved ? "已儲存。" : "";
  el("notice").textContent =
    "只顯示本頁開啟後的儲存狀態。重新整理會清除畫面上的草稿。";
  window.scrollTo(0, 0);
}
async function go(i) {
  if (busy) return;
  busy = true;
  el("retry").hidden = true;
  form.hidden = true;
  el("notice").textContent = "讀取中…";
  try {
    if (!rows[i]) {
      const page = await request("/api/blind?offset=" + rows.length);
      if (rows.length && page.total !== total)
        throw Error("批次已變更，請重新載入。");
      total = page.total;
      rows.push(...page.items);
    }
    if (!total) {
      el("notice").textContent = "此批沒有可標註的回合。";
      return;
    }
    index = i;
    display();
  } catch (e) {
    el("notice").textContent = e.message;
    el("retry").hidden = false;
    el("retry").onclick = () => go(i);
  } finally {
    busy = false;
  }
}
el("next").onclick = () => go(index + 1);
el("back").onclick = () => go(index - 1);
form.oninput = () => {
  const d = drafts.get(index) ?? {};
  for (const id of fields) d[id] = el(id).value;
  d.saved = false;
  drafts.set(index, d);
  el("next").disabled = true;
  el("result").textContent = "尚未儲存";
};
form.onsubmit = async (e) => {
  e.preventDefault();
  if (busy) return;
  const d = drafts.get(index);
  if (!d) return;
  const labels = [d.primary, d.extra1, d.extra2].filter(Boolean);
  if (new Set(labels).size !== labels.length) {
    el("result").textContent = "請移除重複主題。";
    return;
  }
  const row = rows[index];
  if (!el("first").disabled) {
    d.shown = true;
    reveal(row);
    el("category").focus();
    return;
  }
  if (d.saved) return;
  busy = true;
  el("second").disabled = el("back").disabled = true;
  el("result").textContent = "儲存中…";
  try {
    const response = await request("/api/blind/annotations", {
      blind_id: row.blind_id,
      labels,
      emotion: d.emotion === "none" ? null : d.emotion,
      should_handoff: d.handoff === "yes",
      category: d.category,
      flexibility_score: Number(d.score) || null,
      note: d.note.trim(),
    });
    if (response.ok !== true) throw Error("沒有收到儲存確認。");
    d.saved = true;
    el("save").textContent = "更新標註";
    el("next").disabled = index + 1 >= total;
    el("result").textContent =
      index + 1 === total ? "已儲存，這是最後一回合。" : "已儲存。";
  } catch (e) {
    el("result").textContent = e.message + " 未自動重送。";
  } finally {
    busy = false;
    el("second").disabled = false;
    el("back").disabled = index === 0;
  }
};
window.addEventListener("pagehide", () => {
  rows.length = 0;
  drafts.clear();
  form.reset();
  form.hidden = true;
});
window.addEventListener("pageshow", (e) => {
  if (e.persisted) location.reload();
});
go(0);
