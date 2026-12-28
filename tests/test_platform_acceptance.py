"""WP1 acceptance against the local ASGI app, real SQLite and public development data."""
import csv
import io
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app

ROOT = Path(__file__).resolve().parents[1]
BUDGET = 60


@pytest.fixture
def database(api_headers, monkeypatch, tmp_path):
    path = tmp_path / "acceptance.sqlite"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path}")
    monkeypatch.setenv("CSGUARD_QUEUE_CAPACITY", "4")
    return path


def submit(client, ids, defects=()):
    response = client.post("/runs?background=true", json={"scenario_ids": ids, "defects": list(defects)})
    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    assert response.headers["location"] == "/runs/" + response.json()["run_id"]
    return response.headers["location"]


def get(client, path):
    result = client.get(path)
    assert result.status_code == 200
    return result.json()


def finish(client, path, deadline):
    previous = 0
    while time.perf_counter() < deadline:
        run = get(client, path)
        summary = run["summary"]
        assert previous <= summary["progress_pct"] <= 100
        previous = summary["progress_pct"]
        if run["status"] == "done":
            assert previous == 100 and not summary["errors"]
            return run
        assert run["status"] in {"queued", "running"}
        time.sleep(0.02)
    pytest.fail("Background run exceeded time budget")


def test_mock_batch_20x3(database, api_headers, monkeypatch, request):
    monkeypatch.setenv("CSGUARD_JUDGE_MODE", "mock")
    with TestClient(create_app(), headers=api_headers) as c:
        seed = get(c, "/scenarios/SC-001")
        ids = []
        for i in range(20):
            sid = f"SC-WP1-{i:02d}"
            steps = [dict(seed["steps"][0], burst=[{"text": f"訂單 {i+1}，第 {j+1} 次確認出貨時間"}])
                     for j in range(3)]
            item = dict(seed, id=sid, title=sid, steps=steps, targets_defects=[], source="synthetic")
            assert c.post("/scenarios", json=item).status_code == 201
            ids.append(sid)
        start = time.perf_counter()
        try:
            path = submit(c, ids)
            run = finish(c, path, start + BUDGET)
            report = get(c, path + "/report")
        finally:
            elapsed = time.perf_counter() - start
            request.node.user_properties.append(("batch_seconds", round(elapsed, 4)))
        assert elapsed <= BUDGET
        assert run["summary"]["judge_version"] == "mock-llm-v1"
        assert run["summary"]["processed"] == run["summary"]["total"] == 20
        assert {(t["scenario_id"], t["step_index"]) for t in run["turns"]} == {
            (sid, step) for sid in ids for step in range(3)
        }
        assert len(run["turns"]) == len(run["verdicts"]) == report["turns"] == 60
        assert report["needs_review"] == len(report["cases"]) == 60
        assert not report["errors"] and report["run_id"] == run["run_id"]


def test_author_to_export(database, api_headers):
    with TestClient(create_app(), headers=api_headers) as c:
        seed = get(c, "/scenarios/SC-001")
        seed.pop("id")
        added = c.post("/scenarios", json=seed)
        assert added.status_code == 201
        sid = added.json()["id"]
        item = "/scenarios/" + sid
        match = {"If-Match": c.get(item).headers["etag"]}
        seed["title"] = "WP1 驗收"
        assert c.put(item, json=seed, headers=match).status_code == 200
        assert c.put(item, json=seed, headers=match).status_code == 412
        path = submit(c, [sid], ["D1"])
        run = finish(c, path, time.perf_counter() + 15)
        tid = run["turns"][0]["turn_id"]
        case = get(c, path + "/report")["cases"][0]
        assert case["verdict"]["turn_id"] == tid and case["verdict"]["category"] == "R2"
        assert case["verdict"]["citations"] and case["verdict"]["citation_valid"]
        blind = get(c, path + "/blind")["items"][0]["blind_id"]
        for name, category in [("A1", "R2"), ("A2", "N")]:
            data = {"blind_id": blind, "annotator": name, "category": category}
            assert c.post(path + "/blind/annotations", json=data).json() == {"ok": True}
        evaluation = path + "/evaluation?annotator_a=A1&annotator_b=A2"
        before = get(c, evaluation)
        assert before["unresolved"] == 1
        decision = {"turn_id": tid, "annotator": "R", "category": "R2"}
        assert c.post("/annotations", json=decision).status_code == 200
        evaluation += "&adjudicator=R"
        after = get(c, evaluation)
        assert after["unresolved"] == 0 and after["human_vs_human"] == before["human_vs_human"]
        assert after["judge_vs_human"]["agreement"]["hits"] == 1
        assert after["detection"]["hits"] == 1 and after["detection"]["rate"] is None
        export = c.get(path + "/export")
        assert export.status_code == 200 and export.content.startswith(b"\xef\xbb\xbf")
        row, = csv.DictReader(io.StringIO(export.content.decode("utf-8-sig")))
        assert row["turn_id"] == tid and row["category"] == "R2"
        assert {x["annotator"]: x["category"] for x in json.loads(row["annotations"])} == {
            "A1": "R2", "A2": "N", "R": "R2"
        }
    with TestClient(create_app(), headers=api_headers) as c:
        assert get(c, item)["title"] == seed["title"]
        assert get(c, evaluation) == after
        assert get(c, path + "/blind")["items"][0]["blind_id"] == blind
        assert c.get(path + "/export").content == export.content


def test_blind_isolation(database, api_headers, monkeypatch):
    with TestClient(create_app(), headers=api_headers) as c:
        path = submit(c, ["SC-001", "SC-001"], ["D1"])
        run = finish(c, path, time.perf_counter() + 15)
        assert len(run["summary"]["defect_targets"]) == 2
        pages = [path + f"/blind?offset={i}&limit=1" for i in range(2)]
        before = [get(c, url) for url in pages]
        token = before[0]["items"][0]["blind_id"]
        data = {"blind_id": token, "annotator": "A1", "category": "R2", "note": "private-marker"}
        post = path + "/blind/annotations"
        assert c.post(post, json=data).json() == {"ok": True}
        assert get(c, path + "/annotations")["items"][0]["note"] == "private-marker"
        assert [get(c, url) for url in pages] == before
        del c.headers["X-API-Key"]
        assert c.get(pages[0]).status_code == 401
        assert c.post(post, json=data).status_code == 401
    with TestClient(create_app(), headers=api_headers) as c:
        assert [get(c, url) for url in pages] == before
        for page in before:
            raw = json.dumps(page)
            for hidden in (run["run_id"], "SC-001", "defect_targets", "private-marker",
                           "verdict", "citations", "annotation_count", "expected", "bot_entities"):
                assert hidden not in raw
    rotated = secrets.token_hex(32)
    monkeypatch.setenv("CSGUARD_API_KEY", rotated)
    with TestClient(create_app(), headers={"X-API-Key": rotated}) as c:
        assert c.get(pages[0], headers=api_headers).status_code == 401
        assert get(c, pages[0])["items"][0]["blind_id"] != token
        assert c.post(post, json=dict(data, note="stale-token")).status_code == 404
        assert get(c, path + "/annotations")["items"][0]["note"] == "private-marker"


def test_worker_process_recovery(database, api_headers):
    # The child exits without lifespan shutdown while a second job is queued.
    # Only its own temporary SQLite database and in-process mock agent are used.
    child = """
import os
import threading
from fastapi.testclient import TestClient
from app.api.main import create_app
from app.adapters.agent.inprocess import InProcessAgentAdapter

started = threading.Event()
def block(*args, **kwargs):
    started.set()
    threading.Event().wait(15)
    raise TimeoutError

with TestClient(create_app(), headers={"X-API-Key": os.environ["CSGUARD_API_KEY"]}) as c:
    InProcessAgentAdapter.send = block
    def enqueue():
        response = c.post("/runs?background=true", json={"scenario_ids": ["SC-001"]})
        response.raise_for_status()
        return response.headers["location"]
    running = enqueue()
    if not started.wait(5):
        raise RuntimeError("worker never started")
    queued = enqueue()
    for url, expected in [(running, "running"), (queued, "queued")]:
        if c.get(url).json()["status"] != expected:
            raise RuntimeError("unexpected pre-interruption status")
    print(running, queued, flush=True)
    os._exit(17)
"""
    with TestClient(create_app(), headers=api_headers) as c:
        saved = submit(c, ["SC-001"])
        original = finish(c, saved, time.perf_counter() + 15)
    env = dict(os.environ, PYTHONPATH=str(ROOT / "backend"), CSGUARD_JUDGE_MODE="rule",
               DATABASE_URL=f"sqlite:///{database}", AGENT_BASE_URL="")
    result = subprocess.run([sys.executable, "-c", child], env=env, cwd=ROOT,
                            capture_output=True, text=True, timeout=25)
    assert result.returncode == 17, result.stderr
    running, queued = result.stdout.strip().splitlines()[-1].split()
    for _ in range(2):
        with TestClient(create_app(), headers=api_headers) as c:
            assert get(c, saved) == original
            for path in [running, queued]:
                interrupted = get(c, path)
                assert interrupted["status"] == "error"
                assert interrupted["summary"]["error"] == "interrupted"
                assert not interrupted["turns"] and not interrupted["verdicts"]
                report = get(c, path + "/report")
                assert report["pass_rate"] is None and report["execution_error"] == "interrupted"
            assert get(c, "/runs?status=error")["total"] == 2
    with TestClient(create_app(), headers=api_headers) as c:
        fresh = submit(c, ["SC-001"])
        assert finish(c, fresh, time.perf_counter() + 15)["summary"]["pass"] == 1
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
