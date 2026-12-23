"""Run against local Compose services. Print only the D1 run ID for restart checks."""
import argparse
import json
import os
import time
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

client = build_opener(ProxyHandler({}))


def request(path, expected=200, body=None, key=None):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["X-API-Key"] = key
    data = json.dumps(body).encode() if body is not None else None
    req = Request("http://127.0.0.1:18000" + path, data=data, headers=headers)
    try:
        response = client.open(req, timeout=5)
    except HTTPError as exc:
        response = exc
    with response:
        if response.status != expected:
            raise RuntimeError(f"{path}: HTTP {response.status}, expected {expected}")
        return json.load(response)


def verify(run_id, category, verdict):
    path = f"/runs/{run_id}"
    deadline = time.monotonic() + 45
    while True:
        run = request(path)
        if run["status"] == "done":
            break
        if run["status"] == "error" or time.monotonic() >= deadline:
            raise RuntimeError(f"{run_id}: {run['status']}")
        time.sleep(0.25)
    summary = run["summary"]
    if run["run_id"] != run_id or summary["progress_pct"] != 100 or summary["errors"]:
        raise RuntimeError(f"Incomplete run: {run_id}")
    report = request(path + "/report")
    if report["turns"] != 1 or report["errors"] or report["status"] != "done":
        raise RuntimeError(f"Incomplete report: {run_id}")
    if report["passed" if verdict == "pass" else "failed"] != 1:
        raise RuntimeError(f"Unexpected report counts: {run_id}")
    [result] = request(path + "/verdicts")
    [turn] = request(path + "/turns")
    if verdict == "fail":
        [case] = report["cases"]
        if case["turn"] != turn or case["verdict"] != result:
            raise RuntimeError(f"Report evidence mismatch: {run_id}")
    if (result["category"], result["verdict"]) != (category, verdict):
        raise RuntimeError(f"Unexpected verdict: {run_id}")
    if result["turn_id"] != turn["turn_id"] or not result["citation_valid"]:
        raise RuntimeError(f"Invalid evidence: {run_id}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", help="Recheck the saved D1 run without creating new runs")
    args = parser.parse_args()
    if request("/health")["status"] != "ok":
        raise RuntimeError("Unhealthy API")
    if args.verify:
        verify(args.verify, "R2", "fail")
        return
    key = os.environ.get("CSGUARD_API_KEY")
    if not key:
        raise SystemExit("Set CSGUARD_API_KEY first")
    path = "/runs?background=true"
    body = {"scenario_ids": ["SC-001"]}
    request(path, 401, body)
    for defects, category, verdict in [([], "N", "pass"), (["D1"], "R2", "fail")]:
        job = request(path, 202, dict(body, defects=defects), key)
        verify(job["run_id"], category, verdict)
    print(job["run_id"])


if __name__ == "__main__":
    main()
