"""路徑與載入工具。資料檔一律從 data/ 讀，不寫死在程式裡。"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .models import Order, PolicyClause, Scenario

ROOT = Path(os.environ.get("CSGUARD_ROOT", Path(__file__).resolve().parents[2]))
DATA = ROOT / "data"


def load_orders(path: Path | None = None) -> dict[str, Order]:
    path = path or DATA / "orders" / "orders.json"
    return {o["order_id"]: Order(**o) for o in json.loads(path.read_text(encoding="utf-8"))}


def load_policies(path: Path | None = None) -> list[PolicyClause]:
    path = path or DATA / "policies" / "policies.json"
    return [PolicyClause(**p) for p in json.loads(path.read_text(encoding="utf-8"))]


def load_scenarios(directory: Path | None = None) -> dict[str, Scenario]:
    directory = directory or DATA / "scenarios"
    out: dict[str, Scenario] = {}
    for f in sorted(directory.glob("SC-*.json")):
        sc = Scenario(**json.loads(f.read_text(encoding="utf-8")))
        out[sc.id] = sc
    return out
