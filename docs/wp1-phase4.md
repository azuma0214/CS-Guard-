# WP1 第四階段驗收與交接

本次驗證 A 組 FastAPI 與 D 組 live 代理之間的 HTTP 流程。瀏覽器走本機代理，後端使用記憶體、程序內 ShopBot 和規則考官。另以獨立測試檢查 SQLite 重啟。這些結果只證明流程可執行，不能用來估計模型準確度。

## 重跑方式

在乾淨副本使用 Python 3.12 虛擬環境、Node.js 22 以上及 Chrome。留出本機 18000、3210、3211 三個連接埠，依序執行。以下 PowerShell 指令在專案根目錄啟動。套件安裝需要網路，驗收不需要模型金鑰。

~~~powershell
python -m pip install -r requirements.txt
python -m pytest -q
python scripts/platform_acceptance.py
$env:CSGUARD_TESTING = '1'
$env:LLM_PROVIDER = 'mock'
$env:PYTHON = (Get-Command python).Source
Push-Location frontend
try {
    npm ci
    npm install --no-save --package-lock=false playwright@1.56.1
    npm test
    npm run build
} finally {
    Pop-Location
}
node scripts/wp1_live.cjs
node frontend/blind/test.cjs
~~~

GitHub Actions 的 wp1-browser 工作將 Playwright 安裝在暫存目錄，沿用 runner 的 Chrome。test 工作另用 Ruff 檢查 WP1 的 API、儲存、Runner、Reporter 與平台驗收程式，規則範圍為 E9、F。容器由 compose 工作另外驗證。

## 2026-12-29 本機紀錄

基準 90cfedc 加上本分支變更。Windows、Python 3.12.16、Node.js 24.24.0、Playwright 1.62.1、本機 Chrome。沿用與本版鎖檔相同的前端相依環境。以下為本機結果，CI 請依實際提交查閱 Actions。

| 項目 | 驗收結果 |
| --- | --- |
| F1 考題 | 在瀏覽器複製 SC-001，取得新 ID，原題不變。下載副本 JSON 與儲存回應逐欄相同，包含 steps、burst、expected。 |
| 編輯保護 | 透過 live 代理更新副本成功。缺少版本回 428，跨來源寫入回 403，過期版本回 412，最新內容不變。 |
| F6 報告 | SC-001 搭配 D1，背景執行回 202。最後一次量測從點擊到可查看回合為 1.127 秒。重開歷史批次可讀取訂單快照及引用。 |
| F7 覆核 | 先同意 R2 再改為 N，同一人只保留一筆。校準統計直接查後端，未經前端顯示。 |
| 校準測試 | 4 筆合成配對的一致率為 0.75、κ 為 0.5。加入第二位覆核者不改變首位結果。首位修正後兩值為 1，SQLite 重啟後仍保留。無配對時 n 為 0，兩值為 null。 |
| 盲標 | 獨立代理驗證權限、375px 畫面、更新及不同對話隔離。一般覆核與盲標使用不同測試批次。 |
| 回歸 | pytest 303 項通過，含平台驗收 4 項。另跑平台腳本，20 題各 3 回合的 Mock 批次耗時 0.2144 秒。 |

## D 組接手清單

- [ ] F7 在一般覆核代理開放 GET /runs/{run_id}/calibration 給 reviewer、admin，維持 public、盲標代理隔離。回傳 n、agreement、kappa、per_category_recall，前端顯示樣本數、一致率與 κ，null 顯示無資料，0 要顯示數字。儲存或更新後重讀同一批次。
- [ ] 明示校準採每回合第一位人工標註與 AI 比較。正式雙人盲標使用獨立批次及 /evaluation，勿混用。後端校準路由本身未要求金鑰，部署時應限制後端對外連線。
- [ ] 與 A 組一起用公開 SC-001 驗證完成後的畫面。盲標頁只經獨立代理取得資料，不讀一般批次、報告、校準或 defect_targets。

## C 組接手清單

- [ ] F3 提供政策向量檢索實作、模型與索引版本、測試集的樣本數、Recall@k、MRR。與 A 組核對 Retriever.search 的參數與回傳欄位，保留 KeywordRetriever 基準供比較。ShopBot 的 FAQ 向量不能代替政策檢索結果。
- [ ] 與 A、D 組確認模型額度和允許使用的公開案例後，再從網頁執行真實考官。記錄提交版本、模型、judge_version、引用、錯誤與用量。勿把私有評估題、答案、金鑰或原始日誌放進 PR。
- [ ] A 組整合後核對批次 summary.retrieval、回合快照與報告引用，驗證查無條文、逾時和額度耗盡時的結果。
