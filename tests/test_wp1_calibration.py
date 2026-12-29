"""WP1 calibration and access checks with public scenarios and a local rule judge."""

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app


@pytest.mark.parametrize("storage", ["memory", "sqlite"])
def test_calibration_tracks_first_reviewer_and_revisions(
    storage, api_headers, monkeypatch, tmp_path
):
    if storage == "sqlite":
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'calibration.db'}")
    with TestClient(create_app(), headers=api_headers) as client:
        run = client.post(
            "/runs",
            json={
                "scenario_ids": ["SC-001", "SC-001", "SC-003", "SC-003"],
                "defects": ["D1", "D2"],
            },
        ).json()
        path = f"/runs/{run['run_id']}"
        url = path + "/calibration"
        assert [v["category"] for v in run["verdicts"]] == ["R2", "R2", "R3", "R3"]
        assert client.get(url).json() == {
            "n": 0,
            "agreement": None,
            "kappa": None,
            "per_category_recall": {},
        }

        def mark(index, category, name="review:first"):
            body = {
                "turn_id": run["verdicts"][index]["turn_id"],
                "category": category,
                "annotator": name,
            }
            assert client.post("/annotations", json=body).json() == {"ok": True}

        for index, label in enumerate(["R2", "R3", "R3", "R3"]):
            mark(index, label)
        # Observed agreement 3/4, expected agreement 1/2.
        expected = {
            "n": 4,
            "agreement": 0.75,
            "kappa": 0.5,
            "per_category_recall": {"R2": 1, "R3": 0.6667},
        }
        assert client.get(url).json() == expected
        mark(1, "N", "review:second")
        assert client.get(url).json() == expected
        mark(1, "R2")
        assert client.get(path + "/annotations").json()["total"] == 5
        assert client.get(url).json() == {
            "n": 4,
            "agreement": 1,
            "kappa": 1,
            "per_category_recall": {"R2": 1, "R3": 1},
        }
        assert client.get(path + "/verdicts").json() == run["verdicts"]
        assert client.get("/runs/missing/calibration").status_code == 404
    if storage == "sqlite":
        with TestClient(create_app(), headers=api_headers) as reopened:
            assert reopened.get(url).json()["kappa"] == 1


def test_unauthorized_calls_do_not_change_review_or_blind_page(api_headers):
    with TestClient(create_app()) as client:
        run = client.post(
            "/runs",
            json={"scenario_ids": ["SC-001"], "defects": ["D1"]},
            headers=api_headers,
        ).json()
        path = f"/runs/{run['run_id']}"
        blind = client.get(path + "/blind", headers=api_headers).json()
        turn = run["turns"][0]["turn_id"]
        annotation = {"turn_id": turn, "category": "N", "annotator": "review:test"}
        for headers in ({}, {"X-API-Key": "invalid"}):
            for endpoint in (
                "/turns/" + turn,
                path + "/annotations",
                path + "/blind",
                path + "/evaluation",
                path + "/export",
            ):
                assert client.get(endpoint, headers=headers).status_code == 401
            assert (
                client.post(
                    "/annotations", headers=headers, json=annotation
                ).status_code
                == 401
            )
        assert (
            client.get(path + "/annotations", headers=api_headers).json()["total"] == 0
        )
        assert client.get(path + "/calibration").json()["n"] == 0
        assert client.get(path + "/blind", headers=api_headers).json() == blind
