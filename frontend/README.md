# CS-Guard D 組前端 v1.6

## 本機展示

使用 Node.js 22.13 以上及 npm。在儲存庫根目錄執行以下命令。Windows 也可以雙擊 frontend/start.cmd。

```sh
cd frontend
npm ci
npm run build
npm start
```

開啟 http://127.0.0.1:3210/ 。預設 demo 模式不需要金鑰或 FastAPI。建置後也能直接用 Chrome 開啟 frontend/CS-Guard-Offline.html。重新整理會清除本次編輯與模擬歷史。

## 組員驗收

1. 在考題管理展開 SC-001，查看原始訂單。勾選框只負責選題。未篩選時全選 30 題，按「設定測試（30）」。
2. 開始模擬測試，確認進度、執行中題目和異常數。完成後應有通過 18、未通過 7、待覆核 3、異常 2。通過率以 28 個有效判定計算，為 64.3%。
3. 在風險報告按「未通過」，展開 SC-001 和判定依據。比對 1 月 12 日與客戶指定的 1 月 20 日，確認 SHIP-3.2 是實際引用，另有四條未引用參考。檢查 375px 寬時只有表格橫向捲動。
4. 從上方切換至原始 4 案例，檢查 DEMO-001 至 004 的通過、未通過、待覆核與評審逾時，並驗證編輯保留完整 steps[].expected。

## 資料與整合界線

30 題為 D 組本機模擬，重播預設結果，不代表模型表現。模擬匯出格式不等於正式 RunReport。原始模式的四份結果取自 [PR #41 的靜態範例](https://github.com/azuma0214/CS-Guard-/tree/6e7305c5aedb154c123e2a1c26caec16d0d6955d/docs/frontend-demo)。無歷史快照時顯示「無歷史資料」，不回查現在的訂單。未接盲標 API。

A、D 組待共同驗收正式服務。請先核對後端版本、/openapi.json 與 docs/frontend-integration.md，確認 rule 模式及測試權限。僅以 SC-001 驗證背景執行、進度、報告、歷史及 GET /turns/{turn_id} 的 context 與 verdict.citations。不要使用 EV 題、付費模型或真實客戶資料。

若要進行本機連線驗收，從 .env.example 複製 .env，設定 MODE=live、ROLE 與伺服器端 CSGUARD_API_KEY，重新啟動。代理固定連到 127.0.0.1:18000。viewer 唯讀，editor 可改題及啟動測試，reviewer 可查閱受保護的回合與標註，admin 可兼做兩者。使用本機帳號 D 及啟動時的臨時密碼，不分享密碼、金鑰或終端截圖。public 只允許 PUBLIC_RUN_IDS 核准的報告。這是本機驗收代理，尚未接團隊登入。請勿對外部署。

## 測試

先停止本機服務，保留 3210 與 18000 給測試。npm test 會執行型別檢查與模擬代理測試。以下瀏覽器測試需要本機 Chrome 及 Playwright，先完成建置。

```sh
npm install --no-save --package-lock=false playwright
node qa.cjs
node test-batch.cjs
node test-context.cjs
node test-preserve.cjs
node test-row.cjs
node test-hierarchy.cjs
```
