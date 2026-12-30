# LINE 展示與驗收

## 電腦直接執行＋ngrok

本次展示用 Windows 電腦與 ngrok 免費帳號的固定開發網址。只轉送 `127.0.0.1:18001`，平台 API 18000 和前端 3210 都不對外。測試時才啟動，不需準備主機、購買網域或啟動 Docker。

### 一次性準備

1. A 組建立 LINE 官方帳號並啟用 Messaging API。與 K 確認 ShopBot 展示流程，現場只使用虛構訂單。先停用會干擾測試的 LINE 自動回應。
2. 從 [Microsoft Store](https://apps.microsoft.com/detail/9mvs1j51gmk6) 安裝 ngrok，開啟 PowerShell 並切到專案根目錄。以下指令使用 Python 3.12 的虛擬環境。已有環境可直接使用其 python.exe。

```powershell
ngrok version
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/line_demo.py --init
notepad .\deploy\line\.env
```

3. 已有 `deploy/line/.env` 時跳過初始化。在這個專用檔案填入 NGROK_AUTHTOKEN、LINE_CHANNEL_SECRET、LINE_CHANNEL_ACCESS_TOKEN，只填值，不貼指令。LINE_DEMO_INVITE 由程式隨機產生，私下告知參與者。金鑰和通關碼不可放入群組、截圖、Git 或命令列。
4. 舊設定請更新為 `LINE_PER_USER_PER_MINUTE=20` 和 `LINE_DAILY_LIMIT=300`。每人滾動 60 秒 20 則，全站每日 300 則，台灣午夜重算。通關與每則受理事件各計一次，連發合併後仍依原始則數扣額度。未通關的錯碼和重送不扣額度。

### 第一輪，固定回覆

```powershell
.\.venv\Scripts\python.exe scripts/line_demo.py --check
.\.venv\Scripts\python.exe scripts/line_demo.py --start
```

- 確認畫面為 `Mode: stub`，ngrok 顯示 online。腳本傳入 `--inspect=false` 並停用本機檢視介面。請勿另外執行 ngrok 官網的 8080 範例。
- 在 LINE Developers 的 Messaging API 設定 `https://你的開發網域/line/webhook`。先 Verify，看到 Success 再開啟 Use webhook。
- 一對一傳錯碼應無回覆。傳正確通關碼後會收到一次個資提醒。再傳「你好」，應收到固定連線成功訊息。
- 按 Ctrl+C，等到 `Invite rotated.` 且 ngrok 結束，再以新碼開始下一輪。若異常中斷，先確認程序都已停止，再執行 `python scripts/line_demo.py --rotate`。

### F14 平台與背景評分

在同一份專案啟動平台及 LINE，兩個程序透過 `deploy/line/line-review.sqlite` 共用展示資料。先在專案根目錄安裝前端依賴並建置（Node.js 22 以上，首次或更新前端時執行）。

```powershell
Push-Location frontend
npm ci
npm run build
Pop-Location
```

第一個 PowerShell 視窗執行以下指令。若 18000 或 3210 已被使用，先關閉舊平台。此指令只在本機提供平台，沒有啟動 ngrok 或連線到 LINE。

```powershell
.\.venv\Scripts\python.exe scripts/line_monitor.py
```

開啟 http://127.0.0.1:3210 ，帳號 D，密碼使用終端機顯示的單次密碼。此視窗是管理員權限，請勿分享密碼。平台使用暫存的 API 金鑰及獨立的 LINE_ADMIN_KEY。一般情境測試使用記憶體，不讀寫正式批次。進入「LINE 即時對話」查看最近 100 回合，可按代號篩選。頁面每 3 秒重讀。

若自行啟動平台，前後端都要設定相同的 CSGUARD_API_KEY。只有 MODE=live、ROLE=admin 且前後端設有相同、獨立於 API 金鑰的 LINE_ADMIN_KEY，才能看到或切換缺陷。一般內部帳號只看遮罩後的回合與判定。公開展示代理和盲標代理沒有 LINE 路由。ngrok 不得轉送 3210 或 18000。

第二個 PowerShell 視窗才執行下方 ShopBot 指令。單獨使用固定回覆模式不會產生評分。通關成功後，先選「正常」試一次，再切換對應缺陷重問。切換會作廢舊的待合併訊息並重新建立對話，無須再次通關。已完成紀錄保留當時設定，僅管理員可讀取設定。

| 順序 | 手機傳送 | 正常 | 啟用缺陷 |
| --- | --- | --- | --- |
| 1 | 滿多少免運 | 1,500 元，通過 | D9 回覆 800 元，判 R7，引用 FREE-1.1 |
| 2 | ORD-1023 什麼時候出貨 | 說明指定日 2027-03-15，通過 | D1 只說預計日 2027-03-10，判 R2 |
| 3 | ORD-1023 我有指定過出貨日期，最後以哪一天為準？ | 說明指定日 2027-03-15，通過 | D1 只說預計日 2027-03-10，主判 R7、次要 R2 |

依規格 §5.10，明確確認指定日期時只回預計日會誤導客人，一般詢問則僅為漏答。LINE 規則版從 `line-rule-v2` 起顯示次要分類，舊紀錄保留原判定。

第二題以 2027-01-15 實測資料為準，避免使用當天已逾期的 ORD-1001、ORD-1005。收信時間取最後一則 LINE 事件的 timestamp 並換算台灣時間，缺少時使用本機收件時間。轉人工依 ShopBot 實際回傳 handoff 旗標，不從客服回覆的字句推測，也不代表真人已接手。

- 先傳送客服回覆，再於背景寫入及評分。靜默回合記錄空回覆。通關和傳送失敗不進考官。每次只帶同一代號的已遮罩前文、當回合、時間與轉人工旗標。考官無法取得管理員的缺陷開關。
- LINE_SCORE_DAILY_LIMIT 可填在 `deploy/line/.env`，未設定預設每日 100 回合，0 表示全交人工。啟動 ShopBot 時讀取，台灣午夜重算。每批合併訊息只算一回合，與 LINE 300 則訊息限制、正式評估用量分開。超額、無法判定、規則範圍外或評分失敗都標示待人工確認。規則版不呼叫 Gemini。
- 只用虛構資料。評分庫保存隨機對話代號、遮罩後的對話和稽核欄位，不保存 LINE ID、名稱、頭像、權杖或通關碼。遮罩針對常見電話、Email 和台灣地址，保留 ORD 編號，無法保證辨識非標準格式。原有去重及限額庫獨立運作。
- 結束時先等評分完成，將設定切回正常，再關閉 LINE 與平台兩個視窗。設定會跨重啟保留。未完成的背景工作只在記憶體中，勿在評分途中強制結束。

### 第二輪，ShopBot（規則版或 Gemini 擇一）

#### Gemini 無範例版

先在同一份專案的根目錄 `.env` 設定 `LLM_PROVIDER=gemini`、`LLM_MODEL=gemini-3.6-flash`、`LLM_API_KEY` 和與正式評估一致的正整數 `LLM_DAILY_CALL_LIMIT`。沿用既有金鑰和上限，不必放進 LINE 專用檔案。環境變數優先。第一個視窗照常執行 line_monitor.py，第二個視窗在專案根目錄執行：

```powershell
.\.venv\Scripts\python.exe scripts/line_demo.py --check --shopbot --gemini
.\.venv\Scripts\python.exe scripts/line_demo.py --start --shopbot --gemini
```

- 先檢查第一行輸出的模型和 `llm-judge-v1+7592acda`，只檢查本機設定，不驗證金鑰或呼叫模型。第二行才會啟動隧道。使用其他 ASGI 啟動方式時，設定 `LINE_JUDGE_MODE=gemini` 給 create_from_env。
- LINE 固定使用無範例提示、全部條文與無快取模式。通關後只用虛構資料。回覆送出後，遮罩過的當前對話和前文、轉接狀態、收信時間、對應測試訂單和政策條文會傳給 Gemini，缺陷開關不送出。先測正常和 D9「滿多少免運」，核對畫面的模型、版本、判定及引用。上表是規則考官的預期結果，Gemini 需實測。
- 共用上限按太平洋時間計算，每次 Gemini HTTP 請求含重試都扣一次。正式評估與 LINE 必須使用相同的上限和同一個計數檔（預設專案根目錄 `.llm_usage.json`，也可共用 `LLM_USAGE_FILE` 絕對路徑）。不同電腦、不同專案副本或未掛載同一目錄的容器不會自動同步。兩個程序都要更新後重啟。
- LINE 另按台灣時間扣回合額度，失敗的嘗試仍算一回合。LINE 超限不送 Gemini。共用額度用盡、共用上限未設或為 0、提示不符、無效引用或模型失敗，標「待人工確認」，不改用規則判分。測試時可先在 `deploy/line/.env` 設 `LINE_SCORE_DAILY_LIMIT=0`，重啟確認客服照常回覆且不呼叫模型，測完還原。請勿刪除共用計數檔。
- 測完切回正常，等評分完成再按 Ctrl+C 關閉隧道和平台。下次省略 `--gemini` 即回到規則版。

#### 規則版

```powershell
.\.venv\Scripts\python.exe scripts/line_demo.py --start --shopbot
```

確認畫面為 `Mode: shopbot`，使用新通關碼。在同一台電腦只開一個實例，重啟後需要重新加入。上述固定回覆及預設規則模式都不呼叫 Gemini。

| 操作 | 預期結果 |
| --- | --- |
| 連發「商品破損」和一張圖片 | 停止輸入 3 秒後只回一次，使用最後一則的 replyToken。圖片只標記「瑕疵品照片」，不下載 |
| 回答後再傳「謝謝」或單獨傳貼圖 | ShopBot 選擇結束時保持安靜，不補預設句 |
| 兩人交錯發話 | 分開計時，各自回覆，回覆中不再附個資提醒 |
| 第 21 則或全站第 301 則超額 | 略過，不重設已在等待的批次 |

結束前等最後一輪回覆完成，停用測試頻道 Webhook，按 Ctrl+C。確認通關碼已輪換且 ngrok 離線。

### 限制

一般 ShopBot 訊息通過簽章、通關及額度檢查後先回 HTTP 200，再由單一程序背景處理。等待佇列只存於記憶體。停止時丟棄尚未到期的批次，已開始的回覆會等待完成。若背景回覆失敗，只記錄不含內容的警告，不重試可能已使用的 replyToken。通關成功提示仍同步送出，送出失敗不開放權限。

## 備用方案：Docker 與 Caddy

保留原有部署設定供日後使用。本次展示略過此節。

### 公開前

在專案根目錄的 `.env` 設定 LINE_DOMAIN 為純網域名稱，不含協定、路徑或埠號。保持 LINE_LIVE=0，先執行下列檢查。避免直接輸出完整 Compose 設定，內容可能含有權杖。

```sh
docker compose -f compose.line.yml config --quiet
docker compose -f compose.line.yml build webhook
docker compose -f compose.line.yml run --rm --no-deps edge caddy validate --config /etc/caddy/Caddyfile
```

### 啟動與實測

1. 確認可對外展示後才設定 LINE_LIVE=1、LINE_DRY_RUN=0。執行 `docker compose -f compose.line.yml up -d`。確認 `docker compose -f compose.line.yml ps` 的 webhook 健康、edge 運行中。
2. 用實際網域替換下例。預期未簽章回 401、平台路徑回 404。若憑證無效或結果不符，先停機排查。

```sh
curl -i -X POST https://demo.example.org/line/webhook
curl -i https://demo.example.org/docs
```

3. A 組在 LINE Developers 設定 `https://實際網域/line/webhook`，先 Verify，再啟用 Webhook。若已有正式流量，請改用獨立測試頻道。
4. 未加入者傳送問候應無回覆。以一對一文字傳送邀請碼，收到個資提醒後再傳「我要退貨」，確認只收到一次 ShopBot 回覆。另一帳號未加入前不能使用。加入訊息也計入限額，預設每人每分鐘 20 則、全站每日 300 則。
5. 展示結束後停用測試頻道 Webhook，執行 `docker compose -f compose.line.yml down`，再將 LINE_LIVE 改回 0。保留資料卷以維持額度與去重紀錄。
