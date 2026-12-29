# A 組與 B 組交接｜LINE 訊息本機驗收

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
| 群組、不支援的訊息類別、非 active、重送或超量 | 200，略過該事件 |
| 一對一文字、貼圖或圖片 | 測試模式只計數，回 200，不回傳訊息或呼叫模型 |

## 限額與保存

每人滾動 60 秒 20 則，全站台灣時間每日 300 則。可調整 `LINE_PER_USER_PER_MINUTE` 和 `LINE_DAILY_LIMIT`，必須為正整數。計數依接收時間，每個事件單獨判斷。測試模式使用獨立的 `line-dry.sqlite`。SQLite 寫入交易適用共用同一檔案的程序。

只保存事件與使用者的 HMAC 摘要和時間。每次受理訊息時清除滿 48 小時的紀錄，閒置期間不會自動清除。超額事件不留紀錄。更換密鑰會改變摘要，重送去重與個人限額將受影響。

## ShopBot 串接

請依 [電腦直接執行＋ngrok](wp1-line-demo.md) 啟動展示專用入口。上面的本機 dry-run 只做簽章與計數驗收，不應用作公開入口。

ShopBot 按使用者分開累積通過檢查的訊息，收到新訊息時重設 3 秒計時器。貼圖視為結束語，若同批仍有問題則保留問題。圖片只傳瑕疵照片標記。使用最後一則受理事件的 replyToken。空回覆不發送。

參考 [LINE 簽章驗證](https://developers.line.biz/en/docs/messaging-api/verify-webhook-signature/) 和 [Webhook 接收與重送](https://developers.line.biz/en/docs/messaging-api/receiving-messages/)。
