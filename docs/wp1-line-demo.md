# LINE 展示部署與驗收

本文件描述獨立的展示服務。原本的本機測試入口維持不變。沒有公開主機時，只執行 `python -m pytest -q tests/test_line_webhook.py tests/test_line_shopbot.py`。測試跑專案的 ShopBot 引擎，以 HTTP 模擬傳輸攔截 LINE 回覆，不需任何真實金鑰。

## 團隊分工

- A 組準備安裝 Docker Compose 的展示主機與專用網域。先確認網域已指向主機，80 和 443 埠可供 Caddy 使用。平台 API、ShopBot 和 SQLite 均不對外開埠。
- B 組確認展示頻道、回覆規則與虛構訂單。在展示主機根目錄的專案 `.env` 填入 LINE_CHANNEL_SECRET 和 LINE_CHANNEL_ACCESS_TOKEN。不要將內容貼到聊天、PR 或截圖。
- 共同確認額度與參與者。LINE_DEMO_INVITE 使用每場獨立的高隨機性邀請碼，至少 16 個字元，僅交給組員與現場參與者。此碼會經 LINE 傳送，不能使用密碼或任何 API 金鑰。持碼者均可加入，若外洩立即停機輪換。請在現場先提示「請只使用虛構訂單，勿輸入真實個資」。

## 公開前

在專案根目錄的 `.env` 設定 LINE_DOMAIN 為純網域名稱，不含協定、路徑或埠號。保持 LINE_LIVE=0，先執行下列檢查。避免直接輸出完整 Compose 設定，內容可能含有權杖。

```sh
docker compose -f compose.line.yml config --quiet
docker compose -f compose.line.yml build webhook
docker compose -f compose.line.yml run --rm --no-deps edge caddy validate --config /etc/caddy/Caddyfile
```

## 啟動與實測

1. 確認可對外展示後才設定 LINE_LIVE=1、LINE_DRY_RUN=0。執行 `docker compose -f compose.line.yml up -d`。確認 `docker compose -f compose.line.yml ps` 的 webhook 健康、edge 運行中。
2. 用實際網域替換下例。預期未簽章回 401、平台路徑回 404。若憑證無效或結果不符，先停機排查。

```sh
curl -i -X POST https://demo.example.org/line/webhook
curl -i https://demo.example.org/docs
```

3. B 組在 LINE Developers 設定 `https://實際網域/line/webhook`，先 Verify，再啟用 Webhook。若已有正式流量，請改用獨立測試頻道。
4. 未加入者傳送問候應無回覆。以一對一文字傳送邀請碼，收到個資提醒後再傳「我要退貨」，確認只收到一次 ShopBot 回覆。另一帳號未加入前不能使用。加入訊息也計入限額，預設每人每分鐘 5 則、全站每日 100 則。
5. 展示結束後停用測試頻道 Webhook，執行 `docker compose -f compose.line.yml down`，再將 LINE_LIVE 改回 0。保留資料卷以維持額度與去重紀錄。

## 已知限制

- 單一程序使用專案內建 ShopBot 和虛構訂單，不啟用 Gemini、向量查詢或背景評分。邀請資格與對話狀態只存在記憶體，重啟後需以新事件重新加入。
- 回覆同步送出。若 LINE 回覆失敗，Webhook 回 503 並釋放該事件的額度。ShopBot 對話狀態可能已更新。若網路中斷或程序崩潰，無法保證每則訊息恰好回覆一次。僅限受控展示。
- 回覆 API 參考 [LINE Messaging API](https://developers.line.biz/en/reference/messaging-api/#send-reply-message)。入口設定參考 [Caddy reverse_proxy](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)。
