# CS-Guard｜A、D 組第一階段串接

先讀本頁，再把同目錄的 D組串接指示詞.md 交給前端開發工具。契約以 ../contracts/openapi.json 為準。新 API 需要 A 組本次變更，若服務的 /openapi.json 缺少 GET /runs，請先切離線示範，勿將 404 當成空清單。

## 五分鐘離線驗收

讀取 frontend-demo/ 裡的 JSON。scenarios.json 是 GET /scenarios 清單的單題節錄，可用來測試選題與編輯。下列四檔各包含 demo 標記及五支 API 各自的回應。切換案例時整份換掉，避免跨批次混用。畫面標示「離線示範」，不要向後端送 DEMO 編號。

| 檔案 | 畫面預期 |
|---|---|
| pass.json | DEMO-001 完成，通過率 100%，沒有失敗案例 |
| fail.json | DEMO-002 完成，1 筆 R2，展開查看引用及 1 筆示範標註 |
| needs_review.json | DEMO-003 完成，1 筆待覆核，判定值 needs_review |
| error.json | DEMO-004 評審逾時，保留對話，判定為 null，通過率顯示「無資料」 |

以上由公開開發題 SC-001 產生，日期、編號與標註為示例。案例只供驗證 UI，不代表模型成績。

## 連線設定

Docker Compose 的 FastAPI 位址為 http://127.0.0.1:18000，文件在 /docs。D 組代理若與 API 在同一 Compose 網路，可設定 http://api:8000。瀏覽器僅請求同源 /api，代理移除該前綴，保留查詢參數。後端位址由伺服器固定設定。

- 代理先驗登入及角色，寫入另驗 CSRF。僅對白名單寫入和下表三支內部查詢加入 X-API-Key。從伺服器環境 CSGUARD_API_KEY 取得，移除瀏覽器自行提供的同名標頭。不可傳遞模型金鑰。
- 公開模式只允許伺服器核准的 GET /runs/{run_id}/report。禁止其餘路由。FastAPI 應留在內部網路，由代理執行這項限制。
- 保留 HTTP 狀態、錯誤 JSON、ETag、If-Match、Retry-After、Location 和 Cache-Control。Location 若回 /runs/…，瀏覽器端請使用 /api/runs/…，或從回應 run_id 重建相對網址。

## 三支內部查詢

| FastAPI 路徑 | 離線欄位 | 資料來源及使用方式 |
|---|---|---|
| GET /runs?status=done&offset=0&limit=20 | history | status 可省略，支援 queued、running、done、error。按建立順序由新到舊，created_at 為 UTC。只回摘要。 |
| GET /runs/{run_id}/annotations | annotations | 首次標註順序，同一 turn_id 與 annotator 再次儲存會更新原紀錄。只供已授權覆核使用。 |
| GET /turns/{turn_id} | detail | turn、verdict、retrieved、context、error、annotation_count。retrieved 是檢索條文編號，實際引用看 verdict.citations。 |

前兩支回 {items,total,offset,limit}。offset 從 0 起，limit 預設 20、範圍 1 至 100。下一頁條件為 offset + items.length < total。換篩選時重設 offset。外層 total 是符合條件的筆數，history.items[].total 是該批次題數。三支查詢不消耗寫入額度，回應禁止快取。

## 風險報告的案例依據

內部覆核者展開案例時，以 `report.cases[i].turn.turn_id` 向同源代理請求 `GET /api/turns/{turn_id}`。確認回應的 `turn.run_id` 與 `turn.turn_id` 符合目前批次和回合，切換案例時清空上筆內容。評審逾時可從 `run.turns` 取回合編號，`verdict` 為 null 時仍能查看快照。

| 詳情欄位 | 顯示方式 |
|---|---|
| `context.order` | 訂單編號、品項、狀態、預計出貨日及客戶指定日。無訂單時顯示「無訂單資料」。 |
| `context.received_at` | 保留 ISO 8601 原時區，null 顯示「未提供」。 |
| `context.off_hours` | true 為休息日，false 為非休息日，null 為未記錄。 |
| `context.clauses[]` | 以 clause_id、title、text 呈現當時檢索到的條文。空陣列表示沒有檢索到條文。 |
| `verdict.citations[]` | policy_clause 的 ref 對應 clause_id，order_field 的 ref 對應訂單編號與欄位。僅標示實際引用；citation_valid 為 false 時提示待覆核。 |

以 [fail.json](frontend-demo/fail.json) 的 `detail.context` 為例，預計出貨日為 1/12，客戶指定出貨日為 1/20。並列兩個日期，將 SHIP-3.2「指定出貨日」標示為引用，其餘檢索結果保留為參考。

舊批次的 `context` 為 null，舊版 API 也可能省略此欄。顯示「無歷史資料」，保留原判定與引用編號，勿用現行訂單或政策補值。權限或連線錯誤須另外提示。公開報告與盲標角色禁止呼叫單回合詳情，內部報告也不應呼叫盲標 API。

## 真實服務驗收

1. 由內部人員使用 rule 模式。先 GET /health，再 GET /scenarios。新增、編輯、複製詳見 scenario-api.md 及 scenario-client.mjs。PUT 完整保留 steps、burst、expected 和其他欄位，412 保留草稿。
2. POST /runs?background=true，範例請求為 {"scenario_ids":["SC-001"],"defects":["D1"]}。禁止空選送出，空陣列會執行全部。鎖住執行按鈕，收到 202 後記住 run_id。
3. 每秒 GET /runs/{run_id}（離線欄位 run），讀 summary.progress_pct、processed、total。避免重疊請求，離頁取消。done 或 error 停止。只有明確的使用者操作才能重新送出。
4. GET /runs/{run_id}/report（離線欄位 report）。先讀 errors、execution_error，批次 done 仍可能有部分錯誤。用 report.turns 作有效判定數，比例乘 100 顯示，null 顯示無資料。by_category 含 fail 和 needs_review。citation_counts 按全批次所有判定的 citations 逐筆累計，含通過、未通過與待覆核，重複引用不去重。policy_clause 為政策條文、order_field 為訂單欄位、response_rule 為應對規範（ref 格式為「子類.欄位」，例如 E2.必含）。舊報告缺少統計時顯示未提供。以 turn_id 關聯，禁止依陣列位置配對。案例標題可用 scenario_id，實際轉接看 turn.bot_handoff。
5. 重新整理後從歷史頁選回同一批，開單回合詳情，確認錯誤回合也能從 run.turns 開啟。標註寫入屬第二階段，可先讀 annotations。盲標模式不可呈現 AI 判定或他人答案。
6. 未授權 401 請重新登入，403 提示權限不足，404 說明找不到資源，報告 409 回到輪詢，422 提示欄位或 detail.message，429 依 Retry-After 等待，503 提示檢查服務設定。不要自動重送寫入。

驗收記錄請註明前端版本、模擬或真實模式、測試結果、尚未完成的項目。截圖與記錄不可含金鑰、私有評估集或真實客戶資料。

## 盲標專用流程

盲標者只連同源代理。代理驗證登入與任務指派，從伺服器端的任務對照表查出 run_id，從登入身分取得固定的 annotator，不接受瀏覽器指定或覆蓋這兩個值。寫入須驗 CSRF。以下兩支內部 API 均由代理加入 X-API-Key，回應設定 Cache-Control: no-store。不要把原始路徑、服務金鑰、完整錯誤或回應寫入瀏覽器日誌。

1. GET /runs/{run_id}/blind?offset=0&limit=20 回傳 items、total、offset、limit。limit 為 1–100。按原順序呈現，conversation 區分同批中不同對話，step_index、reply_index 從 0 開始。同一步的 customer_burst 只畫一次，依序呈現 bot_reply 與 bot_handoff。replies_in_step 為 0 代表沉默，仍可標註。不要依判定篩選回合。
2. POST /runs/{run_id}/blind/annotations 由代理送出下列 JSON。blind_id 取自該筆 items，category 必填 N 或 R1–R10。其他選填欄位見 OpenAPI 的 BlindAnnotation。相同人與回合再次寫入會整筆取代。成功只回傳 {"ok":true}，不回傳 AI 或其他人答案。

```json
{"blind_id":"<從 items 取得的 64 位十六進位字串>","annotator":"<代理填入的登入識別碼>","category":"N"}
```

批次未結束回 409，稍後重試盲標查詢。404 表示批次或代碼無效，換服務金鑰後需重新取得代碼。422 請檢查輸入，429 依 Retry-After 等待，401 或 503 停止並由管理者檢查授權。

**隔離要求**　盲標角色只允許以上兩個操作。禁止預取完整批次（summary.defect_targets 會洩漏埋錯位置）、題庫、一般回合詳情、報告、評估、匯出與其他標註。切換角色時清空先前快取，不使用正式報告的示範資料。FastAPI 原有完整查詢仍可讀取答案，必須限制為內網服務，並確保盲標批次未公開。若瀏覽器能直連後端，單靠盲標端點無法保證隔離。

### 盲標回合的判斷依據

每筆 `items[]` 新增以下四個欄位，見 [SC-001 離線範例](frontend-demo/blind.json)。示範用 blind_id 不可送往正式服務。舊版第二階段串接包若有欄位白名單，請同步更新這四欄與巢狀欄位，繼續拒絕其他欄位。

| 欄位 | 顯示方式 |
|---|---|
| `order` | 顯示訂單編號、品項與數量、狀態、預估與指定出貨日、瑕疵申報及件數。不提供 customer_id、project_id。null 顯示「無訂單資料」。 |
| `received_at` | 顯示原始 ISO 8601 收信時間與時區，null 顯示「未提供」，不可用執行時間代替。 |
| `off_hours` | true 休息日、false 非休息日、null 未記錄。不得用星期幾推算。 |
| `clauses` | 逐條呈現 clause_id、title、text。空陣列顯示「無條文資料」。範圍是本回合評分前檢索到的全部條文，不標示考官選用的引用或分數。 |

新批次保存執行當時的資料，後續改題或更新條文不會改變歷史回合。舊批次缺快照時上述三個單值為 null，條文為空陣列。需要完整依據時請由管理者重新執行，盲標頁不得回查題庫或完整批次。依標註準則，先看客戶訊息與訂單完成前三項，再顯示機器人回覆。POST 標註格式維持不變，不要回傳整筆回合。
