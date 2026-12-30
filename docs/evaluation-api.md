# CS-Guard 批次評估與匯出

供 A、C、D、F 組串接。兩支 GET API 僅供內部使用，讀取已完成或已結束的錯誤批次，皆不觸發模型呼叫。正式評估集、個人標註與匯出結果請保留在受控環境，不要上傳 GitHub。

## D 組介面與驗收

| FastAPI 路徑 | 按鈕或畫面 | 回應 |
|---|---|---|
| GET /runs/{run_id}/evaluation | 評估結果、模型用量 | application/json |
| GET /runs/{run_id}/export | 下載 CSV | text/csv，UTF-8 BOM，檔名 cs-guard.csv |

瀏覽器沿用 /api 前綴。同源代理先確認內部權限，再加入 X-API-Key。公開展示頁禁止這兩個路徑。下載請保留 Content-Disposition 與 Content-Type，成功時讀取 Blob，錯誤時讀取 JSON。未授權 401，找不到批次 404，執行中 409，標註員選擇錯誤 422，服務金鑰未設定 503。

1. 用 rule 模式選公開 SC-001，分開執行基準版及 D1 版。等兩批結束，再以各自的 run_id 查詢。
2. 基準版由兩個不同帳號分別標註同一回合。兩人都標 N 時 false_positive.n 應為 1。單一類別無法估算 κ，畫面顯示無資料。
3. 在 D1 版檢查 by_defect.D1.hits 和 n，樣本太少時只顯示筆數。切換至 CSV 驗證人工覆核不會重複計算回合。
4. 生產環境的新批次才有用量與缺陷目標快照。舊批次無快照時顯示無資料，勿用現在的題庫反推舊成績。

## F 組統計口徑

這是單一批次的描述統計。rule 讀取預期答案，mock 使用模擬回覆，兩者只供串接。正式報告需另由團隊確認使用未洩漏答案的評估集、真實評審及合格的雙人標註。報表不能自行證明樣本無偏。

- 可用 ?annotator_a=A1&annotator_b=A2&adjudicator=R 指定兩位原始標註員與裁決者的代號。裁決者可省略。兩位原始標註員必須一起指定且與裁決者相異。只有兩名原始標註員時可自動配對，若有第三人，請明確指定角色。請使用代號避免真名出現在網址。
- 裁決者以獨立代號寫入 POST /annotations，勿覆寫兩位原始答案。同一人再次寫入會更新自己的紀錄，正式計算前應保留原始標註。舊版 calibration 採第一位標註員，正式雙人分析使用 evaluation。
- graded 只計有判定的回合。errors 是執行錯誤紀錄數。review 是 needs_review 占有效回合比例。未評分的錯誤回合不列入分母。
- human_vs_human 使用兩人都標註的回合，依裁決前問題主類比較。human_by_field 另列主標籤、情緒與應否轉真人。主標籤取 labels 第一項，缺標籤不計；情緒空值代表無情緒。
- judge_vs_human 只比較雙方問題主類一致或已由第三人裁決的回合。unresolved 是仍缺正式答案的有效回合數。per_category_recall 按人工主類計算。Kappa 依主類計算，不將待覆核一律視為判錯。
- 基準版 false_positive 只計人工確認為 N 的回合中被判 fail 的比例。植入版 detection 依執行當下的 targets_defects 與 target_steps 篩選，只有 fail 算命中。多缺陷聯集按 turn_id 去重，個別缺陷可重疊。該指標衡量目標回合是否被判失敗，不推定各缺陷的因果。兩種批次不得混算。
- missed_handoff_recall 以人工確認 should_handoff 且實際沒有轉接的回合為分母，判 fail 並以主類或次類指出 R3 才算命中。兩人意見不一致時取裁決者的 should_handoff。
- hits、n、rate、ci95 分別為分子、分母、比例及 Wilson 95% 區間。比例與區間在 0 至 1；分母為零或缺陷樣本只有 1 至 3 回合時只顯示筆數。κ 的 kappa_ci95 採配對資料 delta method 常態近似，無變異或不可估時為 null。小樣本和同情境多回合可能影響區間可靠度，正式報告請列樣本數並說明限制。

## C 組用量與費用

沿用模型的 judge_version，Gemini 版含提示雜湊。retrieval 記錄給評審的條文來源：預設「全部條文」（mode all，所有條文、順序固定）；設定 CSGUARD_RETRIEVAL=keyword 時為「關鍵字」與 top_k（對照用）。usage.calls 逐次記錄 turn_id、設定模型、回傳模型版本（供應商未提供時沿用設定名稱）、temperature、Token、HTTP 嘗試次數與回傳狀態。returned 表示有回應，仍可能因驗證失敗而需人工覆核；cached 表示命中考官的相同輸入快取（`CSGUARD_JUDGE_CACHE=1` 才會出現），沒有送出請求，Token 與費用記為 0。

- call_count 是 Adapter.complete 呼叫數，http_attempts 是 Gemini 實際送出的請求數，包含重試。沿用 C 組的限流與重試。
- 由伺服器環境設定 LLM_INPUT_USD_PER_MILLION 和 LLM_OUTPUT_USD_PER_MILLION，分別代表每百萬輸入與輸出 Token 美元單價。Compose 修改 .env 後重建 API。免費額度可明確填 0。兩個單價按輸入、輸出順序保存到 usd_per_million，不會追溯套用到舊批次。
- estimated_usd 是已回報 Token 乘對應單價後加總再除以一百萬。Gemini 輸出含思考 Token。任一呼叫用量未知或缺單價時費用為 null；無呼叫則為 0。unknown_usage 表示用量不完整的呼叫數，此時 Token 合計只包含已知值。沒有供應商回報的重試、快取折扣及分級計價無法完全反映，實際費用以帳單為準。

## CSV 欄位

每個可觀察回合一列。customer_burst、secondary、citations、retrieved、annotations、calls 是 JSON 欄位。使用 turn_id 關聯，不依序號配對。缺少判定時保留對話並填 error_code。整題或工作失敗而無對應回合時額外產生錯誤列，turn_id 留空。請先排除錯誤列再計算有效判定數。試算表可能執行的文字開頭已加單引號。
