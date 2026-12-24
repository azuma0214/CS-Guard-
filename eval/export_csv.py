"""One row per observed turn. Text columns are untrusted spreadsheet input."""
import csv
import io
import json
from collections import defaultdict


def cell(value):
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if isinstance(value, str):
        value = value.replace("\x00", "")
        if value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(tuple("=+-@＝＋－＠")):
            return "'" + value
    return value


def export_csv(run, annotations):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["run_id", "status", "scenario_id", "turn_id", "step_index", "reply_index",
                     "customer_burst", "bot_reply", "bot_handoff", "verdict", "category", "secondary",
                     "reason", "confidence", "citations", "retrieved", "judge_version",
                     "annotations", "calls", "error_code"])
    labels, calls = defaultdict(list), defaultdict(list)
    for ann in annotations:
        labels[ann.turn_id].append(ann.model_dump())
    for call in run.summary.get("usage", {}).get("calls", []):
        calls[call["turn_id"]].append(call)
    scores = {v.turn_id: v.model_dump() for v in run.verdicts}
    errors = run.summary.get("errors", [])
    by_turn = {e["turn_id"]: e["code"] for e in errors if "turn_id" in e}
    for t in run.turns:
        tid = t.turn_id
        v = scores.get(tid, {})
        row = [run.run_id, run.status, t.scenario_id, tid, t.step_index, t.reply_index,
               [m.model_dump() for m in t.customer_burst], t.bot_reply, t.bot_handoff,
               v.get("verdict"), v.get("category"), v.get("secondary"), v.get("reason"),
               v.get("confidence"), v.get("citations"), run.retrieved.get(tid, []),
               v.get("judge_version", run.summary.get("judge_version")), labels[tid],
               calls[tid], by_turn.get(tid)]
        writer.writerow(map(cell, row))
    for e in errors + ([{"code": run.summary["error"]}] if run.summary.get("error") else []):
        if "turn_id" not in e:
            writer.writerow(map(cell, [run.run_id, run.status, e.get("scenario_id")] + [""]*16 + [e["code"]]))
    return stream.getvalue().encode("utf-8-sig")
