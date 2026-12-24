# 考題編輯器串接說明

本頁的「考題」對應 Scenario。一題可以有多個對話步驟。題庫管理介面供有權限的組員使用，公開展示頁維持唯讀。評估集 EV- 另行管理，避免混入一般試跑。

## 請求與回應

| 操作 | FastAPI 路徑 | 成功時 |
|---|---|---|
| 讀取清單 | `GET /scenarios?tag=查詢` | 200，回傳陣列，省略 tag 可讀全部 |
| 開啟編輯 | `GET /scenarios/{id}` | 200，取得完整題目與 ETag |
| 新增 | `POST /scenarios` | 201，取得題目、Location 與 ETag。省略 id 會產生 SC- 編號 |
| 編輯 | `PUT /scenarios/{id}` | 200，回傳完整題目與新 ETag。路徑編號不可改，未填選項重設為預設值 |

寫入格式見 [scenario-write.schema.json](../contracts/scenario-write.schema.json)，回傳格式見 [scenario.schema.json](../contracts/scenario.schema.json)。
寫入沿用 X-API-Key，計入每分鐘寫入次數，不消耗每日執行批次。請用 SQLite 保留題目。記憶體模式重啟會丟失變更。
SQLite 的同編號資料優先於種子 JSON。API 不修改原檔，也不會自動同步至其他資料庫或離線評估腳本。已送出的批次保留送出時的考題及評分規則。

## D 組表單

1. 清單用標題、標籤、通道篩選。點「新增」開空白草稿，點「編輯」先讀單題並保留 ETag。編輯時保留整份 JSON，只更新表單有操作的欄位，鎖定編號。
2. 「情境設定」填 title、tags、channel、persona、order_ref。沒有訂單就送 null。手動編號以 SC- 開頭，留空時省略 id。
3. 「客戶怎麼問」用 steps 表示依序對話，每步的 burst 放一組連發訊息，sent_at_ms 從 0 依序遞增或相同。附件用 marker 描述。
4. 「預期怎麼答」在各步 expected 設定 labels、must_mention、must_handoff 等。標籤是預期分類，實際判定依目前接入的評審能力而定。
5. 送出時停用儲存按鈕。成功後以回傳物件和新版 ETag 取代草稿，再刷新清單。複製時移除 id 後走新增。匯出可將單題 data 序列化為 JSON。
6. 「儲存後試跑」另送 `POST /runs`，內容為 `{ "scenario_ids": ["剛儲存的編號"] }`。僅在儲存成功後執行，避免意外跑全部。

## 前端範例

[scenario-client.mjs](scenario-client.mjs) 使用瀏覽器 fetch。以下為同一份草稿的新增與編輯流程。

```js
import { questions } from "./scenario-client.mjs";

const created = await questions.create({
  title: "詢問指定出貨日期",
  order_ref: "ORD-1001",
  steps: [{
    burst: [{ text: "我指定哪一天出貨？" }],
    expected: { labels: ["A2"], must_mention: ["2027-01-20"] }
  }]
});

const draft = await questions.load(created.data.id);
draft.data.title = "核對指定出貨日期";
const saved = await questions.update(draft);
```

範例假設 D 組的伺服器提供同源 `/api/scenarios` 代理，去除 /api 前綴後轉送至 FastAPI。代理尚須由前端專案接上。伺服器先驗證登入、編輯權限與防跨站請求，再針對允許的寫入路徑加入伺服器環境變數中的 X-API-Key。不可在前端打包金鑰或把代理開放給匿名使用者。轉送 If-Match，保留 ETag、Location、Retry-After、原始狀態碼與錯誤 JSON。避免覆寫 ETag。開發時也可用後端 /docs 直接驗證。

| 狀態 | 表單處理 |
|---|---|
| 401、503 | 檢查代理授權或伺服器金鑰，保留草稿 |
| 404 | 提示找不到原題，可複製為新題 |
| 409 | 編號已使用，提示更換或留空 |
| 412 | 保留本地草稿，另取最新題目比對，讓使用者確認後再儲存 |
| 422 | 依 detail 陣列的 loc 標示欄位，若為物件則顯示 detail.message |
| 429 | 依 Retry-After 秒數暫停儲存 |

PUT 允許不帶 If-Match 的工具直接覆寫，前端範例要求帶上版本。網路中斷時先確認清單，避免重送新增造成重複題目。
