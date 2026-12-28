"""FAQ 資料檢查：12 類齊全、問法足夠、條文存在、佔位符只用訂單欄位。"""
import json
import re

from app.config import load_policies
from app.models import Order

LABELS = {"A1", "A2", "A3", "A4", "B1", "B2", "B3", "C1", "D1", "D2", "G1", "G2"}


def test_faq_data():
    with open("data/faq/faq.json", encoding="utf-8") as f:
        faq = json.load(f)
    clauses = {p.clause_id for p in load_policies()}
    fields = set(Order.model_fields) | {"product_info"}
    assert {x["label"] for x in faq} == LABELS and len(faq) == len(LABELS)
    questions = [q for x in faq for q in x["questions"]]
    assert len(questions) == len(set(questions))
    for x in faq:
        assert len(x["questions"]) >= 3
        assert x["clause_ids"] and set(x["clause_ids"]) <= clauses, x["faq_id"]
        assert set(re.findall(r"{(\w+)}", x["answer"])) <= fields, x["faq_id"]
