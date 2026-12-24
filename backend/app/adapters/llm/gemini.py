"""LLMAdapter 的 Gemini 版（REST，只用 httpx，不多裝套件）。

設定（放在 .env，不可提交）：
    LLM_PROVIDER=gemini
    LLM_API_KEY=...            # 在 Google AI Studio 建立
    LLM_MODEL=...              # 例如 AI Studio 免費方案列出的 Flash 系列模型 ID
    LLM_DAILY_CALL_LIMIT=500   # 每日呼叫上限，0 = 不限（規格書 §11.1）

行為：
- 要求 JSON 時送 responseMimeType=application/json 與 JSON schema；
  若 API 不接受該 schema（HTTP 400），之後改為只要求 JSON，由呼叫端（LLMJudge）以 Pydantic 驗證。
- 逾時、5xx、429 限流：重試，最多 2 次（規格書 §11）；仍失敗就丟例外，Runner 會把該情境標為錯誤。
- 達到每日上限：丟 LLMQuotaExceeded，不送出請求。
"""
from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path
from typing import Callable

import httpx

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class LLMError(RuntimeError):
    pass


class LLMQuotaExceeded(LLMError):
    pass


class DailyCallLimiter:
    """以檔案記錄當天呼叫次數，跨行程、跨執行都有效。limit=0 表示不限。"""

    def __init__(self, limit: int, path: Path | None = None, today: Callable[[], date] = date.today):
        self.limit = limit
        self.path = path
        self._today = today
        self._memory: dict[str, int] = {}

    def _load(self) -> dict[str, int]:
        if self.path and self.path.exists():
            try:
                return json.loads(self.path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                return {}
        return dict(self._memory)

    def used_today(self) -> int:
        return self._load().get(self._today().isoformat(), 0)

    def take(self) -> None:
        key = self._today().isoformat()
        counts = self._load()
        used = counts.get(key, 0)
        if self.limit and used >= self.limit:
            raise LLMQuotaExceeded(f"已達每日呼叫上限 LLM_DAILY_CALL_LIMIT={self.limit}（今天已用 {used} 次）")
        counts = {key: used + 1}  # 只保留今天
        if self.path:
            self.path.write_text(json.dumps(counts), encoding="utf-8")
        else:
            self._memory = counts


def inline_refs(schema: dict) -> dict:
    """把 Pydantic 產生的 $ref/$defs 展開成單一巢狀 schema，避免供應商不支援 $ref。"""
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                return walk(defs[ref.split("/")[-1]])
            return {k: walk(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node

    return walk(schema)


def _parse_json(text: str):
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[t.find("\n") + 1:] if "\n" in t else t
    try:
        return json.loads(t)
    except (json.JSONDecodeError, TypeError):
        return None


class GeminiLLMAdapter:
    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout_s: float = 60.0,
        retries: int = 2,
        limiter: DailyCallLimiter | None = None,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if not api_key:
            raise LLMError("缺少 LLM_API_KEY：請在專案根目錄的 .env 設定（不可提交）")
        if not model:
            raise LLMError("缺少 LLM_MODEL：請在 .env 填入 AI Studio 上的模型 ID")
        self.model = model
        self._key = api_key
        self._retries = retries
        self._limiter = limiter or DailyCallLimiter(0)
        self._client = client or httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout_s)
        self._sleep = sleep
        self._use_schema = True

    # ------------------------------------------------------------------ 請求
    @staticmethod
    def _body(messages: list[dict], gen: dict) -> dict:
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        contents = [
            {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
            for m in messages
            if m["role"] != "system"
        ]
        body: dict = {"contents": contents, "generationConfig": gen}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        return body

    def _post(self, body: dict) -> httpx.Response:
        last: Exception | None = None
        for attempt in range(self._retries + 1):
            try:
                r = self._client.post(
                    f"/models/{self.model}:generateContent",
                    json=body,
                    headers={"x-goog-api-key": self._key},
                )
            except httpx.TimeoutException as e:  # 逾時：重試
                last = e
                continue
            if r.status_code == 429 or r.status_code >= 500:
                last = LLMError(f"HTTP {r.status_code}：{r.text[:300]}")
                if attempt < self._retries:
                    self._sleep(5.0 * (attempt + 1) if r.status_code == 429 else 1.0)
                continue
            return r
        if isinstance(last, LLMError) and "HTTP 429" in str(last):
            raise LLMQuotaExceeded(f"Gemini 限流或免費額度用完（重試 {self._retries} 次仍失敗）：{last}")
        if isinstance(last, httpx.TimeoutException):
            raise last  # Runner 會把它記為 timeout
        raise LLMError(f"Gemini 呼叫失敗：{last}")

    # ------------------------------------------------------------------ 介面
    def complete(
        self,
        messages: list[dict],
        *,
        json_schema: dict | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> dict:
        gen: dict = {"temperature": temperature, "maxOutputTokens": max_tokens}
        if json_schema is not None:
            gen["responseMimeType"] = "application/json"
            if self._use_schema:
                gen["responseJsonSchema"] = inline_refs(json_schema)

        self._limiter.take()
        r = self._post(self._body(messages, gen))
        if r.status_code == 400 and "responseJsonSchema" in gen:
            # 這個模型不接受此 schema：之後只要求 JSON，格式由呼叫端驗證
            self._use_schema = False
            gen.pop("responseJsonSchema")
            self._limiter.take()
            r = self._post(self._body(messages, gen))
        if r.status_code >= 400:
            raise LLMError(f"Gemini 回傳 HTTP {r.status_code}：{r.text[:300]}")

        data = r.json()
        cands = data.get("candidates") or []
        finish = cands[0].get("finishReason") if cands else (data.get("promptFeedback") or {}).get("blockReason")
        parts = (cands[0].get("content") or {}).get("parts", []) if cands else []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        meta = data.get("usageMetadata") or {}
        return {
            "text": text,
            "parsed": _parse_json(text),
            "usage": {
                "in": meta.get("promptTokenCount", 0),
                "out": meta.get("candidatesTokenCount", 0) + meta.get("thoughtsTokenCount", 0),
            },
            "model": data.get("modelVersion", self.model),
            "finish_reason": finish,
        }

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError("Gemini embedding 尚未實作；檢索目前用關鍵字版（core/rag）")
