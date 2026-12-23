"""分類表、契約新欄位，以及與規格書 §5.2 的一致性。"""
import re
from pathlib import Path

from app.models import (
    CANDIDATE_DEFECT_IDS, CATEGORIES, DEFECT_IDS, EMOTION_CODES, LEGACY_INTENT_TO_CODE,
    MAJORS, TAXONOMY, Annotation, ChatContext, Expected, Order, Scenario, major_of, mvp_codes,
)

ROOT = Path(__file__).resolve().parents[1]


def test_every_code_has_a_known_major():
    assert all(major_of(c) in MAJORS for c in TAXONOMY)
    assert set(MAJORS) == {major_of(c) for c in TAXONOMY}


def test_legacy_intents_map_to_existing_codes():
    assert set(LEGACY_INTENT_TO_CODE.values()) <= set(TAXONOMY)


def test_emotion_codes_are_in_taxonomy_and_e_major():
    assert set(EMOTION_CODES) <= set(TAXONOMY)
    assert all(major_of(c) == "E" for c in EMOTION_CODES)


def test_new_risk_categories_exist():
    assert CATEGORIES["R8"] == "越界回覆"
    assert CATEGORIES["R9"] == "複合需求漏答"


def test_candidate_defects_do_not_overlap_implemented_ones():
    assert not set(CANDIDATE_DEFECT_IDS) & set(DEFECT_IDS)


def test_mvp_count_matches_spec_decision():
    assert len(mvp_codes()) == 18


def test_taxonomy_matches_spec_table():
    spec = (ROOT / "docs" / "CS-Guard-spec.md").read_text(encoding="utf-8")
    sec = spec[spec.index("### 5.2"): spec.index("### 5.3")]
    rows = re.findall(r"^\| ([A-G]\d) \| ([^|]+?) \| .*? \| (是|後續) \|$", sec, flags=re.M)
    assert rows, "找不到 §5.2 的分類表"
    from_spec = {code: (name.strip(), mvp == "是") for code, name, mvp in rows}
    assert from_spec == TAXONOMY


def test_new_fields_have_safe_defaults():
    e = Expected()
    assert e.labels == [] and e.emotion is None and e.no_reply is False and e.forbidden == []
    assert Order(order_id="O", customer_id="c", project_id="p", items=[], estimated_ship_date="2027-01-12",
                 status="已付款").defective_qty == 0
    assert ChatContext().channel == "chat"
    assert Annotation(turn_id="t", annotator="a").labels == []


def test_scenario_accepts_form_channel_and_selected_labels():
    sc = Scenario(id="SC-X", title="表單多選", channel="form", selected_labels=["B2", "C3"],
                  received_at="2027-01-05T02:10:00+08:00",
                  steps=[{"burst": [{"text": "商品有問題想退"}]}])
    assert sc.channel == "form" and sc.selected_labels == ["B2", "C3"]
