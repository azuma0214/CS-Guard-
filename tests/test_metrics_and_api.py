import pytest
from fastapi.testclient import TestClient

from eval.metrics import calibration, cohens_kappa
from app.models import Annotation, Verdict


def test_kappa_known_values():
    assert cohens_kappa(["a", "a", "b", "b"], ["a", "a", "b", "b"]) == 1.0
    # 手算：A 判 y 35、n 15；B 判 y 30、n 20；一致 25+10=35 筆
    # po = 35/50 = 0.7；pe = (35*30 + 15*20)/50² = 0.54；kappa = (0.7-0.54)/(1-0.54)
    a = ["y"] * 25 + ["y"] * 10 + ["n"] * 5 + ["n"] * 10
    b = ["y"] * 25 + ["n"] * 10 + ["y"] * 5 + ["n"] * 10
    assert cohens_kappa(a, b) == pytest.approx(0.16 / 0.46, abs=1e-9)
    assert cohens_kappa([], []) is None
    with pytest.raises(ValueError):
        cohens_kappa(["a"], ["a", "b"])


def test_calibration_agreement_and_recall():
    verdicts = [Verdict(turn_id=f"T{i}", category=c) for i, c in enumerate(["R2", "N", "R3", "N"])]
    anns = [Annotation(turn_id=f"T{i}", annotator="A1", category=c) for i, c in enumerate(["R2", "N", "R2", "N"])]
    cal = calibration(verdicts, anns)
    assert cal["n"] == 4 and cal["agreement"] == 0.75
    assert cal["per_category_recall"]["R2"] == 0.5


@pytest.fixture
def client(api_headers):
    from app.api.main import create_app
    return TestClient(create_app(), headers=api_headers)


def test_api_flow(client):
    assert client.get("/health").json() == {"status": "ok"}
    scs = client.get("/scenarios").json()
    assert len(scs) >= 20
    assert all("連發訊息" in s["tags"] for s in client.get("/scenarios", params={"tag": "連發訊息"}).json())

    run = client.post("/runs", json={"defects": ["D2"], "scenario_ids": ["SC-003", "SC-004"]}).json()
    assert run["status"] == "done" and run["summary"]["fail"] == 2
    rid = run["run_id"]
    assert len(client.get(f"/runs/{rid}/turns").json()) == 2
    verdicts = client.get(f"/runs/{rid}/verdicts").json()
    assert {v["category"] for v in verdicts} == {"R3"}

    turn_id = verdicts[0]["turn_id"]
    assert client.post("/annotations", json={"turn_id": turn_id, "annotator": "A1", "category": "R3"}).json()["ok"]
    cal = client.get(f"/runs/{rid}/calibration").json()
    assert cal["n"] == 1 and cal["agreement"] == 1.0


def test_api_errors_use_code_message(client):
    r = client.post("/runs", json={"scenario_ids": ["SC-nope"]})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "unknown_scenario"
    assert client.get("/runs/R-none").status_code == 404
