"""把規格書的分類與應對規範原文放進評審提示（規格書 §9.1：整份 §5.2 與 §5.4）。

直接從 docs/CS-Guard-spec.md 擷取，規格改了，提示就跟著改，不必手動同步。
擷取範圍：
- §5.2 至 §5.5：分類、瑕疵類規則、應對規範、多標籤順序
- §5.10：違反哪一欄對應哪個風險類別、主要類別的優先順序（不含契約變更的說明）
- §6：風險類別定義
【】內的來源標註（訪談、團隊決定）對評分沒有用，移除以節省 token。
"""
from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from pathlib import Path

from ..config import ROOT

SPEC_PATH = ROOT / "docs" / "CS-Guard-spec.md"

# (開始標題, 結束標記)；結束標記那一行不包含在內
_SECTIONS = [
    ("### 5.2 ", "### 5.6 "),
    ("### 5.10 ", "- 對契約的影響"),
    ("## 6. ", "## 7. "),
]
_SOURCE_NOTE = re.compile(r"【[^】]*】")


def _between(lines: list[str], start: str, end: str) -> list[str]:
    try:
        i = next(n for n, line in enumerate(lines) if line.startswith(start))
    except StopIteration:
        raise ValueError(f"規格書找不到「{start.strip()}」，提示無法組成") from None
    j = next((n for n in range(i + 1, len(lines)) if lines[n].startswith(end)), None)
    if j is None:
        raise ValueError(f"規格書找不到「{end.strip()}」，提示無法組成")
    return lines[i:j]


@lru_cache(maxsize=4)
def load_playbook(path: Path = SPEC_PATH) -> str:
    lines = path.read_text(encoding="utf-8").splitlines()
    parts = ["\n".join(_between(lines, start, end)).strip() for start, end in _SECTIONS]
    text = "\n\n".join(parts)
    text = _SOURCE_NOTE.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", text)


def playbook_version(text: str) -> str:
    """提示內容的短雜湊，寫進 judge_version，結果才能追溯到用了哪一版規範（規格書 §11 可重現）。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
