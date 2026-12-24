import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.adapters.agent.inprocess import InProcessAgentAdapter
from app.api.main import create_app
from app.config import load_scenarios

QUESTION = {"title": "查詢出貨時間", "tags": ["查詢"], "steps": [
    {"burst": [{"text": "什麼時候出貨？"}], "expected": {"labels": ["A1"]}}
]}


def test_create_edit_copy_and_run(api_headers):
    with TestClient(create_app()) as c:
        assert c.post("/scenarios", json=QUESTION).status_code == 401
        created = c.post("/scenarios", json=QUESTION, headers=api_headers)
        assert created.status_code == 201
        item, url = created.json(), created.headers["location"]
        assert url == "/scenarios/" + item["id"]
        assert item in c.get("/scenarios", params={"tag": "查詢"}).json()
        assert c.get(url).headers["etag"] == created.headers["etag"]
        assert c.put(url, json=item).status_code == 401
        c.headers.update(api_headers)
        assert c.post("/scenarios", json=item).status_code == 409
        assert c.put("/scenarios/SC-missing", json=QUESTION).status_code == 404
        assert c.put(url, json=dict(item, id="SC-other")).status_code == 422
        item["steps"][0]["burst"][0]["text"] = "編輯後的訊息"
        headers = {"If-Match": created.headers["etag"]}
        updated = c.put(url, json=item, headers=headers)
        assert updated.status_code == 200 and updated.json() == item
        assert updated.headers["etag"] != created.headers["etag"]
        assert c.put(url, json=QUESTION, headers=headers).status_code == 412
        assert c.get(url).json() == item
        run = c.post("/runs", json={"scenario_ids": [item["id"]]}).json()
        assert run["turns"][0]["customer_burst"][0]["text"] == "編輯後的訊息"
        del item["id"]
        assert c.post("/scenarios", json=item).json()["id"] != created.json()["id"]


@pytest.mark.parametrize("bad", [
    {"steps": [{"burst": [{"text": "a"}], "expected": {"must_menton": ["typo"]}}]},
    {"id": "../x"}, {"title": "   "}, {"steps": []}, {"steps": [{"burst": []}]},
    {"steps": [{"burst": [{"text": " "}]}]}, {"order_ref": "missing"},
    {"target_steps": [1]}, {"selected_labels": ["ZZ"]}, {"received_at": "2026-12-24"},
    {"steps": [{"burst": [{"text": "a", "sent_at_ms": 2}, {"text": "b", "sent_at_ms": 1}]}]},
])
def test_bad_question_is_not_saved(api_headers, bad):
    with TestClient(create_app(), headers=api_headers) as c:
        res = c.post("/scenarios", json={**QUESTION, "id": "SC-invalid", **bad})
        assert res.status_code == 422
        assert res.json()["detail"][0]["loc"][0] == "body"
        assert c.get("/scenarios/SC-invalid").status_code == 404


def test_sqlite_persists_overrides_without_changing_seed(api_headers, tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'q.sqlite'}")
    with TestClient(create_app(), headers=api_headers) as c:
        for item in c.get("/scenarios").json():
            assert c.put("/scenarios/" + item["id"], json=item).status_code == 200
        seed = c.get("/scenarios/SC-001").json()
        updated = c.put("/scenarios/SC-001", json=dict(seed, title="新版")).json()
        new = c.post("/scenarios", json=dict(QUESTION, id="SC-new")).json()
    assert load_scenarios()["SC-001"].title == seed["title"]
    with TestClient(create_app()) as c:
        assert c.get("/scenarios/SC-001").json() == updated
        assert c.get("/scenarios/SC-new").json() == new


def test_duplicate_create_and_shared_limit(api_headers, monkeypatch):
    monkeypatch.setenv("CSGUARD_WRITES_PER_MINUTE", "1")
    with TestClient(create_app(), headers=api_headers) as c, ThreadPoolExecutor(2) as pool:
        def create(_):
            return c.post("/scenarios", json=dict(QUESTION, id="SC-race")).status_code
        assert sorted(pool.map(create, range(2))) == [201, 409]
        assert c.put("/scenarios/SC-race", json=QUESTION).status_code == 429


def test_queued_run_uses_original_question_and_rubric(api_headers, monkeypatch):
    started, release = threading.Event(), threading.Event()
    original = InProcessAgentAdapter.send

    def blocked(self, *args, **kwargs):
        started.set()
        assert release.wait(5)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(InProcessAgentAdapter, "send", blocked)
    body = {"scenario_ids": ["SC-001"]}
    with TestClient(create_app(), headers=api_headers) as c:
        try:
            assert c.post("/runs?background=true", json=body).status_code == 202
            assert started.wait(3)
            queued = c.post("/runs?background=true", json=body).headers["location"]
            item = c.get("/scenarios/SC-001").json()
            item["steps"][0]["expected"]["must_mention"] = ["不可能的回覆"]
            assert c.put("/scenarios/SC-001", json=item).status_code == 200
        finally:
            release.set()
        for _ in range(200):
            run = c.get(queued).json()
            if run["status"] == "done":
                break
            time.sleep(0.01)
        assert run["verdicts"][0]["verdict"] == "pass"
        assert c.post("/runs", json=body).json()["verdicts"][0]["verdict"] == "fail"
