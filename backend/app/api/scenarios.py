"""Scenario authoring. Publish new snapshots only after successful storage writes."""
import hashlib
import threading
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response

from ..adapters.base import StorageAdapter
from ..models import DEFECT_IDS, TAXONOMY, Scenario, ScenarioWrite
from .guard import WriteGuard


def etag(item: Scenario) -> str:
    digest = hashlib.sha256(item.model_dump_json().encode()).hexdigest()
    return f'"{digest}"'


def validate(item: Scenario, storage: StorageAdapter):
    def invalid(field, message):
        raise HTTPException(422, [{"loc": ["body", *field], "msg": message, "type": "value_error"}])

    if item.order_ref is not None and storage.get_order(item.order_ref) is None:
        invalid(["order_ref"], "找不到指定訂單")
    if set(item.selected_labels) - TAXONOMY.keys():
        invalid(["selected_labels"], "未知的主題標籤")
    if set(item.targets_defects) - set(DEFECT_IDS):
        invalid(["targets_defects"], "未知的缺陷代碼")
    if any(i < 0 or i >= len(item.steps) for i in item.target_steps or []):
        invalid(["target_steps"], "步驟索引須從 0 起算且在題目範圍內")
    if item.received_at is not None:
        try:
            received = datetime.fromisoformat(item.received_at)
            if received.tzinfo is None:
                raise ValueError
        except ValueError:
            invalid(["received_at"], "請使用含時區的 ISO 8601 時間")
    for i, step in enumerate(item.steps):
        path = ["steps", i]
        if step.idle_after_ms < 0:
            invalid([*path, "idle_after_ms"], "等待時間不可為負數")
        if set(step.expected.labels) - TAXONOMY.keys():
            invalid([*path, "expected", "labels"], "未知的主題標籤")
        previous = 0
        for j, msg in enumerate(step.burst):
            field = [*path, "burst", j]
            if msg.sent_at_ms < previous:
                invalid([*field, "sent_at_ms"], "時間不可為負數或早於前一則訊息")
            previous = msg.sent_at_ms
            if msg.type == "text" and not msg.text.strip():
                invalid([*field, "text"], "請填寫客戶訊息")
            if msg.type != "text" and not (msg.marker.strip() or msg.text.strip()):
                invalid([*field, "marker"], "請填寫附件標記或說明")


class ScenarioCatalog:
    def __init__(self, seeds: dict[str, Scenario], storage: StorageAdapter, guard: WriteGuard):
        self.storage = storage
        self.guard = guard
        self.items = {**seeds, **storage.scenario_overrides()}
        self.lock = threading.Lock()

    def get(self, sid: str) -> Scenario:
        if sid not in self.items:
            raise HTTPException(404, {"code": "not_found", "message": f"沒有情境 {sid}"})
        return self.items[sid]

    def save(self, data: ScenarioWrite, sid: str | None = None, match: str | None = None):
        if sid is not None and data.id not in (None, sid):
            raise HTTPException(422, {"code": "id_mismatch", "message": "編輯時不可變更考題編號"})
        key = sid or data.id or f"SC-{uuid.uuid4().hex}"
        item = Scenario(**{**data.model_dump(), "id": key, "title": data.title.strip()})
        validate(item, self.storage)
        with self.lock:
            if sid is None:
                if key in self.items:
                    raise HTTPException(409, {"code": "duplicate_id", "message": "考題編號已存在"})
            else:
                current = self.get(sid)
                if match is not None and match not in ("*", etag(current)):
                    raise HTTPException(412, {"code": "stale_scenario", "message": "考題已變動，請重新載入"})
            self.guard.reserve("scenario")
            self.storage.save_scenario(item)
            self.items = {**self.items, key: item}
        return item


def scenario_routes(catalog: ScenarioCatalog, errors: dict) -> APIRouter:
    router = APIRouter()
    protected = [Depends(catalog.guard.authorize)]
    version = {"ETag": {"schema": {"type": "string"}, "description": "題目版本，更新時傳入 If-Match"}}

    @router.get("/scenarios", response_model=list[Scenario])
    def list_scenarios(tag: str | None = Query(None)) -> list[Scenario]:
        return [s for s in catalog.items.values() if not tag or tag in s.tags]

    @router.get("/scenarios/{scenario_id}", responses={200: {"headers": version}})
    def get_scenario(scenario_id: str, response: Response) -> Scenario:
        item = catalog.get(scenario_id)
        response.headers["ETag"] = etag(item)
        return item

    @router.post("/scenarios", status_code=201, dependencies=protected, responses={
        **errors, 201: {"headers": {**version, "Location": {"schema": {"type": "string"}}}},
        409: {"description": "Duplicate scenario ID"},
    })
    def create_scenario(data: ScenarioWrite, response: Response) -> Scenario:
        """新增考題。省略 id 時自動產生新編號。"""
        item = catalog.save(data)
        response.headers["Location"] = f"/scenarios/{item.id}"
        response.headers["ETag"] = etag(item)
        return item

    @router.put("/scenarios/{scenario_id}", dependencies=protected, responses={
        **errors, 200: {"headers": version}, 404: {"description": "Scenario not found"},
        412: {"description": "Scenario changed since last read"},
    })
    def update_scenario(scenario_id: str, data: ScenarioWrite, response: Response,
                        if_match: str | None = Header(None)) -> Scenario:
        """完整取代考題，未提供的選填欄位會重設。建議攜帶讀取時的 ETag。"""
        item = catalog.save(data, scenario_id, if_match)
        response.headers["ETag"] = etag(item)
        return item

    return router
