"""考官的相同輸入快取（規格 §11.1：相同輸入使用快取，但穩定性實驗須停用快取）。

只存「考官輸出已通過格式驗證」的結果；key 是模型、提示版本與完整輸入（訊息、JSON schema、
temperature 等）的雜湊，所以提示或條文一改就自動換新 key，不會拿到舊結果。
預設關閉：設 CSGUARD_JUDGE_CACHE=1 才開。展示題重複跑與穩定性實驗都需要每次真的呼叫。
快取只存在本機（.llm_cache/，已列入 .gitignore），不含金鑰。
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from ..config import ROOT

DEFAULT_DIR = ROOT / ".llm_cache" / "judge"


def cache_enabled() -> bool:
    return os.getenv("CSGUARD_JUDGE_CACHE", "").strip().lower() in {"1", "true", "yes", "on"}


class JudgeCache:
    def __init__(self, directory: Path | None = None):
        self.dir = Path(directory or os.getenv("CSGUARD_JUDGE_CACHE_DIR") or DEFAULT_DIR)

    @staticmethod
    def key(model: str | None, version: str, messages: list[dict], options: dict) -> str:
        payload = json.dumps(
            {"model": model, "judge_version": version, "messages": messages, "options": options},
            ensure_ascii=False, sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _path(self, key: str) -> Path:
        return self.dir / key[:2] / f"{key}.json"

    def get(self, key: str) -> dict | None:
        try:
            return json.loads(self._path(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None  # 沒有快取或檔案壞掉：當作沒命中，重新呼叫

    def put(self, key: str, result: dict) -> None:
        keep = {k: result[k] for k in ("parsed", "model", "usage", "usage_available") if k in result}
        path = self._path(key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(keep, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)  # 先寫暫存檔再換名，同時寫入也不會讀到一半的檔案
        except OSError:
            pass  # 快取寫不進去不影響判定


def make_judge_cache() -> JudgeCache | None:
    return JudgeCache() if cache_enabled() else None
