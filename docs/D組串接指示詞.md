# 給 D 組 Codex 的指示詞

你是 CS-Guard D 組前端工程師。請直接完成第一階段前後端串接並執行測試。沿用現有 UI、路由和套件管理方式。若只有「CS-Guard_D組設計展示版.html」，保留它作為互動與視覺參考，於 frontend/ 建立 React、TypeScript、Tailwind CSS 與 Recharts 專案，使用 Node.js、Express 同源代理。不要修改 A 組後端、契約或原始展示檔，不要提交或推送。

先讀 docs/frontend-integration.md、docs/scenario-api.md、docs/scenario-client.mjs、contracts/openapi.json 和 docs/frontend-demo/*.json。對照實際服務的 /openapi.json，列出差異後繼續完成可做的部分。

## 實作順序

1. 共用 API client 與雙模式。demo 模式從 scenarios.json 讀取題庫，從其餘四份固定 JSON 讀取 history、run、report、detail、annotations，顯示離線標記，不發出後端請求。live 模式只走同源 /api。連線失敗時明確顯示錯誤，不能無提示改用假資料。
2. 代理採方法與路徑白名單。驗證登入、角色與 CSRF。所有寫入及 GET /runs、GET /runs/{run_id}/annotations、GET /turns/{turn_id} 由伺服器加入 X-API-Key。禁止金鑰進入前端、網址、儲存空間或日誌。公開版只允許核准批次的唯讀報告。尚無登入時預設拒絕受保護操作，提供 demo 模式。
3. 情境庫保留原型的搜尋、標籤、通道、勾選及複製。新增多步編輯，保留完整 JSON。編輯用 ETag 和 If-Match，412 保留草稿並提示重新比對。複製移除 id，等伺服器回傳新編號。
4. 執行頁禁止空選、重複送出。POST /api/runs?background=true，只送勾選的 scenario_ids。收到 202 每秒讀取 GET /api/runs/{run_id}，顯示進度、成功與異常狀態，完成或離頁停止輪詢。歷史頁 GET /api/runs 依 status 篩選、offset 和 limit 分頁，重新整理後可開啟歷史報告。
5. 風險報告讀 GET /api/runs/{run_id}/report。以有效判定回合為分母，區分執行錯誤、fail 和 needs_review。null 顯示無資料。實際轉接讀 bot_handoff。內部覆核者展開案例時以 case.turn.turn_id 呼叫 GET /api/turns/{turn_id}，讀取 detail.context 的 order、received_at、off_hours、clauses。依 verdict.citations 區分引用與檢索結果。舊批次缺快照顯示「無歷史資料」。請用 frontend-demo/fail.json 比對預計 1/12 與指定 1/20。公開及盲標角色禁止讀取單回合詳情。顯示引用、信心度、對話、檢索編號及標註人數。保留下載 JSON。內部覆核者可分頁查看本批標註；正式人工寫入與盲標另列第二階段。
6. 四個畫面均提供載入、空白、錯誤及重試狀態。請求被取消或批次切換時忽略舊回應。依交接文件處理 401、403、404、409、412、422、429、503。

## 驗收與交付

請實際執行型別檢查、測試與 production build。測試四份 fixture、空選、重複點擊、輪詢停止、跨頁、過期版本、未授權、錯誤回合無判定、公開頁拒絕寫入。檢查桌機及手機版。若服務已就緒，使用已授權的本機 rule 模式及 SC-001 驗證一次完整流程，不呼叫付費模型，不使用 EV 評估題。最後列出修改檔案、啟動方式、環境變數名稱、測試結果及需要 A 組處理的問題。未執行的測試請明列。

## 盲標畫面補充
依 docs/frontend-integration.md「盲標專用流程」實作獨立代理白名單。僅由伺服器對應任務與登入身分，使用 GET /runs/{run_id}/blind 和 POST /runs/{run_id}/blind/annotations。禁止以完整批次資料在前端刪欄位。驗收時檢查瀏覽器 Network 與快取，確認沒有 summary.defect_targets、原始編號、考官判定或他人答案，並測試越權讀取及冒名寫入均被代理拒絕。
