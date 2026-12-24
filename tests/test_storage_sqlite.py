"""SQLite integration checks using a temporary database and an in-process ShopBot."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.adapters.storage.sqlite import SQLiteStorageAdapter
from app.models import Annotation, RunResult


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_repeated_scenario_isolation(tmp_path, monkeypatch, api_headers, backend):
    monkeypatch.delenv("AGENT_BASE_URL", raising=False)
    url = "memory" if backend == "memory" else f"sqlite:///{tmp_path / '測試.sqlite'}"
    monkeypatch.setenv("DATABASE_URL", url)
    runs = []
    with TestClient(create_app(), headers=api_headers) as client:
        for defects in ([], ["D1"]):
            response = client.post("/runs", json={"scenario_ids": ["SC-001"], "defects": defects})
            assert response.status_code == 200, response.text
            runs.append(response.json())
        good, bad = runs
        assert good["verdicts"][0]["verdict"] == "pass"
        assert bad["verdicts"][0]["category"] == "R2"
        assert good["turns"][0]["turn_id"] != bad["turns"][0]["turn_id"]
        for run, category in [(good, "N"), (bad, "N"), (bad, "R2")]:
            ann = {"turn_id": run["turns"][0]["turn_id"], "annotator": "F",
                   "category": category, "note": "指定出貨日"}
            assert client.post("/annotations", json=ann).status_code == 200
        check_results(client, runs)
    if backend == "sqlite":
        with TestClient(create_app(), headers=api_headers) as client:
            check_results(client, runs)


def check_results(client, runs):
    for run in runs:
        url = "/runs/" + run["run_id"]
        assert client.get(url).json() == run
        for key in ("turns", "verdicts"):
            assert client.get(f"{url}/{key}").json() == run[key]
        scores = client.get(url + "/calibration").json()
        assert scores["n"] == 1
        assert scores["agreement"] == 1


def test_atomic_write_and_annotation_order(tmp_path, monkeypatch, api_headers):
    monkeypatch.delenv("AGENT_BASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", "memory")
    with TestClient(create_app(), headers=api_headers) as client:
        assert client.post("/annotations", json={"turn_id": "missing", "annotator": "D"}).status_code == 404
        run = RunResult.model_validate(client.post("/runs", json={"scenario_ids": ["SC-001"] * 2}).json())
    db = SQLiteStorageAdapter({}, [], tmp_path / "test.sqlite")
    with pytest.raises(sqlite3.IntegrityError):
        db.save_run(run.model_copy(update={"verdicts": run.verdicts + run.verdicts}))
    assert db.get_run(run.run_id) is None
    assert db.list_turns(run.run_id) == []
    db.save_run(run)
    assert db.get_run(run.run_id) == run
    with pytest.raises(KeyError):
        db.save_annotation(Annotation(turn_id="missing", annotator="F"))
    for name, note in [("F", "初稿"), ("D", "複核"), ("F", "修訂")]:
        db.save_annotation(Annotation(turn_id=run.turns[0].turn_id, annotator=name, note=note))
    reopened = SQLiteStorageAdapter({}, [], db.path)
    assert [a.note for a in reopened.list_annotations(run.run_id)] == ["修訂", "複核"]
