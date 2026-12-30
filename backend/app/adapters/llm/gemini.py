"""LLMAdapter 的 Gemini 版（REST，只用 httpx，不多裝套件）。

設定（放在 .env，不可提交）：
    LLM_PROVIDER=gemini
    LLM_API_KEY=...            # 在 Google AI Studio 建立
    LLM_MODEL=...              # 例如 AI Studio 免費方案列出的 Flash 系列模型 ID
    LLM_DAILY_CALL_LIMIT=20    # 每日請求上限，0 = 不限（規格書 §11.1）；重試也算
    LLM_MIN_INTERVAL_SECONDS=13  # 兩次請求的最短間隔；免費方案每分鐘 5 次 → 13 秒

行為：
- 要求 JSON 時送 responseMimeType=application/json 與 JSON schema；
  若 API 不接受該 schema（HTTP 400），之後改為只要求 JSON，由呼叫端（LLMJudge）以 Pydantic 驗證。
- 逾時、5xx、429 限流：重試，最多 2 次（規格書 §11）；仍失敗就丟例外，Runner 會把該回合標為錯誤。
  429 若是「每日」額度用完就不重試；有 retryDelay 時照它等。
- 每一次 HTTP 請求（含重試、schema 退回）都計入每日上限；達到上限丟 LLMQuotaExceeded，不送出請求。
- 每日次數依美國太平洋時間的日期計算，與 Google 免費額度的重置時間一致（台灣時間 16:00 或 15:00）。
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from contextlib import closing
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import httpx

from .usage import sent_request

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class LLMError(RuntimeError):
    pass


class LLMQuotaExceeded(LLMError):
    pass


def pacific_today() -> date:
    """Google 免費額度在美國太平洋時間午夜重置，所以「今天」用太平洋時間的日期。"""
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("America/Los_Angeles")).date()
    except Exception:  # 容器缺少時區資料時，用太平洋標準時間 UTC-8 近似（夏令時間會差 1 小時）
        return datetime.now(timezone(timedelta(hours=-8))).date()


class DailyCallLimiter:
    """以檔案記錄當天請求次數，跨行程、跨執行都有效。limit=0 表示不限。"""

    def __init__(self, limit: int, path: Path | None = None, today: Callable[[], date] = pacific_today):
        self.limit = limit
        self.path = path
        self._today = today
        self._memory: dict[str, int] = {}
        self._lock = threading.Lock()

    def _load(self) -> dict[str, int]:
        if self.path:
            try:
                counts = json.loads(self.path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return {}
            if not isinstance(counts, dict) or any(type(v) is not int or v < 0 for v in counts.values()):
                raise LLMError("每日用量紀錄異常")
            return counts
        return dict(self._memory)

    def used_today(self) -> int:
        return self._load().get(self._today().isoformat(), 0)

    def take(self) -> None:
        # Serialize read/check/write across independent platform and LINE processes.
        # Keep the existing JSON counter and release the lock before HTTP or retries.
        with self._lock:
            if not self.path:
                return self._reserve()
            with closing(sqlite3.connect(str(self.path) + ".lock.sqlite")) as db, db:
                db.execute("BEGIN IMMEDIATE")
                self._reserve()

    def _reserve(self) -> None:
        key = self._today().isoformat()
        counts = self._load()
        used = counts.get(key, 0)
        if self.limit and used >= self.limit:
            raise LLMQuotaExceeded(
                f"已達每日請求上限 LLM_DAILY_CALL_LIMIT={self.limit}（太平洋時間 {key} 已用 {used} 次）"
            )
        counts = {key: used + 1}  # 只保留今天
        if self.path:
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(counts), encoding="utf-8")
            tmp.replace(self.path)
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


def _is_daily_quota(text: str) -> bool:
    """429 是每日額度用完（重試也沒用），還是每分鐘限流（等一下就好）。"""
    return "PerDay" in text or "per day" in text.lower()


def _retry_delay(text: str) -> float | None:
    """讀 Google 錯誤內容的 retryDelay（例如 "13s"），上限 60 秒。"""
    m = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', text)
    return min(float(m.group(1)), 60.0) if m else None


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
        clock: Callable[[], float] = time.monotonic,
        min_interval_s: float = 0.0,
        embed_model: str = "gemini-embedding-001",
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
        self._clock = clock
        self._min_interval = max(0.0, min_interval_s)
        self._last_sent: float | None = None
        self._use_schema = True
        self.embed_model = embed_model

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

    def _pace(self, at_least: float = 0.0) -> None:
        """離上一次請求不足最短間隔（或伺服器要求的等待）就先等，避免撞到每分鐘上限。"""
        wait = at_least
        if self._last_sent is not None and self._min_interval:
            wait = max(wait, self._min_interval - (self._clock() - self._last_sent))
        if wait > 0:
            self._sleep(wait)

    def _send(self, body: dict, path: str | None = None) -> httpx.Response:
        self._limiter.take()  # 每一次真的送出去都算，包括重試
        self._last_sent = self._clock()
        sent_request()
        return self._client.post(
            path or f"/models/{self.model}:generateContent",
            json=body,
            headers={"x-goog-api-key": self._key},
        )

    def _post(self, body: dict, path: str | None = None) -> httpx.Response:
        last: Exception | None = None
        server_wait = 0.0
        for attempt in range(self._retries + 1):
            self._pace(server_wait)
            server_wait = 0.0
            try:
                r = self._send(body, path)
            except httpx.TimeoutException as e:  # 逾時：重試
                last = e
                continue
            if r.status_code == 429:
                if _is_daily_quota(r.text):
                    raise LLMQuotaExceeded(f"Gemini 今日免費額度已用完（HTTP 429）：{r.text[:300]}")
                last = LLMError(f"HTTP 429：{r.text[:300]}")
                server_wait = _retry_delay(r.text) or 5.0 * (attempt + 1)
                continue
            if r.status_code >= 500:
                last = LLMError(f"HTTP {r.status_code}：{r.text[:300]}")
                server_wait = 1.0
                continue
            return r
        if isinstance(last, LLMError) and "HTTP 429" in str(last):
            raise LLMQuotaExceeded(f"Gemini 限流（重試 {self._retries} 次仍失敗）：{last}")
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

        r = self._post(self._body(messages, gen))
        if r.status_code == 400 and "responseJsonSchema" in gen:
            # 這個模型不接受此 schema：之後只要求 JSON，格式由呼叫端驗證
            self._use_schema = False
            gen.pop("responseJsonSchema")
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
            "usage_available": "promptTokenCount" in meta and "candidatesTokenCount" in meta,
            "usage": {
                "in": meta.get("promptTokenCount", 0),
                "out": meta.get("candidatesTokenCount", 0) + meta.get("thoughtsTokenCount", 0),
            },
            "model": data.get("modelVersion", self.model),
            "finish_reason": finish,
        }

    def embed(self, texts: list[str]) -> list[list[float]]:
        """把多段文字轉成向量（用於 §5.6 FAQ 相似度）。一次最多送 100 段；每送一次算一次呼叫。"""
        vectors: list[list[float]] = []
        for start in range(0, len(texts), 100):
            batch = texts[start:start + 100]
            body = {"requests": [
                {"model": f"models/{self.embed_model}", "content": {"parts": [{"text": t}]},
                 "taskType": "SEMANTIC_SIMILARITY"}
                for t in batch
            ]}
            r = self._post(body, f"/models/{self.embed_model}:batchEmbedContents")
            if r.status_code != 200:
                raise LLMError(f"Gemini embedding 失敗：HTTP {r.status_code}：{r.text[:300]}")
            vectors.extend(e["values"] for e in r.json()["embeddings"])
        return vectors
