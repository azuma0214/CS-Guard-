# A 組與 B 組交接｜LINE 文字訊息本機驗收

目前只在本機驗證入口。請勿把測試服務接到正式頻道。平台主 API 不掛載這條路由。

## 離線重現

在專案根目錄啟用已安裝專案依賴的 Python 環境後執行 `python -m pytest -q tests/test_line_webhook.py`。測試使用虛構事件和暫存資料庫，無須 LINE 帳號或 Gemini 金鑰。

手動測試時只在本機 `.env` 設定自訂的測試用 `LINE_CHANNEL_SECRET` 和 `LINE_DRY_RUN=1`。不要填真實權杖。從根目錄啟動：

```sh
python -m uvicorn app.api.line_webhook:create_from_env --factory --app-dir backend --host 127.0.0.1 --port 18001 --no-access-log
```

將 `{"events":[]}` 的 UTF-8 原始位元組用測試密鑰做 HMAC-SHA256，再把結果用 Base64 編碼放入 `x-line-signature`，以相同位元組 POST 至 `http://127.0.0.1:18001/line/webhook`。驗證成功回 200。空事件不扣額度，也無法證明 ShopBot 能回話。

| 條件 | 結果 |
| --- | --- |
| 缺密鑰、未接處理器且收到有效文字、儲存或處理失敗 | 503 |
| 缺簽章、重複或不符 | 401 |
| 超過 1 MiB | 413 |
| 簽章正確但 JSON 或必要欄位有誤 | 400，整批不處理 |
| 群組、非文字、非 active、重送或超量 | 200，略過該事件 |
| 一對一有效文字 | 測試模式只計數，回 200，不回傳訊息或呼叫模型 |

## 限額與保存

暫定每人滾動 60 秒 5 則，全站台灣時間每日 100 則。可調整 `LINE_PER_USER_PER_MINUTE` 和 `LINE_DAILY_LIMIT`，必須為正整數。計數依接收時間，每個事件單獨判斷。測試模式使用獨立的 `line-dry.sqlite`。SQLite 寫入交易適用共用同一檔案的程序。

只保存事件與使用者的 HMAC 摘要和時間。每次受理文字時清除滿 48 小時的紀錄，閒置期間不會自動清除。超額事件不留紀錄。更換密鑰會改變摘要，重送去重與個人限額將受影響。

## B 組串接與上線前待辦

1. B 組確認測試頻道與 ShopBot 回覆流程。真實密鑰與存取權杖只放部署端的 `.env`，不要貼進聊天或 PR。
2. 透過 `create_line_app(secret, path, handler)` 傳入同步處理器。每次收到一個 `LineMessage`，以 `user_key` 區分對話、`event_key` 去重。`text` 和 `reply_token` 僅當次使用，不記錄內容、權杖或個資。先回覆，再背景評分。
3. 處理器拋錯時釋放該筆額度並回 503。重送會略過已成功的事件。程序在預留後中斷可能漏處理，外部回覆成功後拋錯也可能重複回覆。正式接入前需確保交付可復原且同一事件只回覆一次。
4. A、B 組確認組員與展示現場的准入方式、提示「請只使用虛構訂單，勿輸入真實個資」及正式額度，再安排 HTTPS 網址、LINE Verify 和端對端驗收。目前尚未開放外網或實作參與者准入。

參考 [LINE 簽章驗證](https://developers.line.biz/en/docs/messaging-api/verify-webhook-signature/) 和 [Webhook 接收與重送](https://developers.line.biz/en/docs/messaging-api/receiving-messages/)。

另見 [LINE 展示部署與驗收](wp1-line-demo.md)。展示服務使用獨立入口，預設關閉。
