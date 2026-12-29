"""§15.3 第 1 項：政策條文檢索的正確率（Recall@k、MRR）。

用法：
    python eval/retrieval_metrics.py              # 關鍵字、關鍵字＋複合問題分開（不呼叫 API）
    python eval/retrieval_metrics.py --embed      # 加上 embedding 檢索（缺的向量才送，約 1 次呼叫）

輸入：data/retrieval/queries.json（客人問句 → 評審應引用的條文）、data/policies/policies.json
輸出：每題排名存在 eval/out/retrieval_rows.csv；平均值印在畫面上

指標：
- Recall@k：每題「應引用的條文」有幾成出現在前 k 名，再對所有題目平均。
- MRR：每題第一個應引用條文的名次取倒數（第 1 名 = 1、第 2 名 = 0.5，前 10 名都沒有 = 0），再平均。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from app.config import load_policies  # noqa: E402
from app.core.rag.faq_match import build_vectors, cosine, load_vectors, save_vectors  # noqa: E402
from app.core.rag.retriever import KeywordRetriever, search_split, split_questions  # noqa: E402

QUERIES = ROOT / "data" / "retrieval" / "queries.json"
KS = (1, 3, 5)
DEPTH = 10  # MRR 只看前 10 名
DEFAULT_EMBED_MODEL = "gemini-embedding-001"


def recall_at_k(ranked: list[str], relevant: list[str], k: int) -> float:
    return len(set(ranked[:k]) & set(relevant)) / len(relevant)


def reciprocal_rank(ranked: list[str], relevant: list[str], depth: int = DEPTH) -> float:
    for i, cid in enumerate(ranked[:depth], 1):
        if cid in relevant:
            return 1 / i
    return 0.0


def evaluate(rank, queries: list[dict], ks=KS) -> dict:
    """rank(text) → 條文編號清單（名次由前到後）。回傳每題結果與平均值。"""
    rows = []
    for q in queries:
        ranked = rank(q["text"])
        rows.append({
            "id": q["id"], "ranked": ranked[:DEPTH],
            **{f"recall@{k}": recall_at_k(ranked, q["relevant"], k) for k in ks},
            "rr": reciprocal_rank(ranked, q["relevant"]),
        })
    n = len(rows)
    summary = {f"recall@{k}": round(sum(r[f"recall@{k}"] for r in rows) / n, 4) for k in ks}
    summary["mrr"] = round(sum(r["rr"] for r in rows) / n, 4)
    summary["n"] = n
    return {"summary": summary, "rows": rows}


def keyword_ranker(policies):
    retriever = KeywordRetriever(policies)
    return lambda text: [c["clause_id"] for c in retriever.search(text, DEPTH)]


def split_ranker(policies):
    """平台實際用法：整句查詢 + 複合問題分開檢索（search_split）。"""
    retriever = KeywordRetriever(policies)
    return lambda text: [c["clause_id"] for c in search_split(retriever, text, split_questions(text), DEPTH)]


def clause_text(p) -> str:
    return f"{p.title}：{p.text}"


def embedding_ranker(policies, vectors: dict[str, list[float]]):
    items = [(p.clause_id, vectors[clause_text(p)]) for p in policies]

    def rank(text: str) -> list[str]:
        q = vectors[text]
        return [cid for cid, _ in sorted(items, key=lambda x: (-cosine(q, x[1]), x[0]))]
    return rank


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--embed", action="store_true", help="加上 embedding 檢索（需要 .env 的金鑰）")
    ap.add_argument("--vectors", type=Path, default=ROOT / "eval/out/retrieval_vectors.json")
    ap.add_argument("--csv", type=Path, default=ROOT / "eval/out/retrieval_rows.csv")
    args = ap.parse_args()

    queries = json.loads(QUERIES.read_text(encoding="utf-8"))["queries"]
    policies = load_policies()
    rankers = {"keyword": keyword_ranker(policies), "keyword+split": split_ranker(policies)}

    if args.embed:
        from app.adapters.llm.factory import load_dotenv, make_llm

        load_dotenv()
        model = os.environ.get("LLM_EMBED_MODEL") or DEFAULT_EMBED_MODEL
        texts = [clause_text(p) for p in policies] + [q["text"] for q in queries]
        cached = load_vectors(args.vectors, model)
        todo = [t for t in dict.fromkeys(texts) if t not in cached]
        print(f"embedding {model}：要送 {len(todo)} 句（{-(-len(todo) // 100)} 次呼叫）")
        vectors = build_vectors(texts, make_llm().embed, cached) if todo else cached
        if todo:
            args.vectors.parent.mkdir(parents=True, exist_ok=True)
            save_vectors(args.vectors, model, vectors)
        rankers[f"embedding ({model})"] = embedding_ranker(policies, vectors)

    args.csv.parent.mkdir(parents=True, exist_ok=True)
    with args.csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["retriever", "query_id", "relevant", *[f"recall@{k}" for k in KS], "rr", "top5"])
        print(f"{'檢索方式':<34}" + "".join(f"Recall@{k:<4}" for k in KS) + "MRR")
        for name, rank in rankers.items():
            result = evaluate(rank, queries)
            s = result["summary"]
            print(f"{name:<34}" + "".join(f"{s[f'recall@{k}']:<10.3f}" for k in KS) + f"{s['mrr']:.3f}")
            rel = {q["id"]: q["relevant"] for q in queries}
            for r in result["rows"]:
                w.writerow([name, r["id"], " ".join(rel[r["id"]]), *[r[f"recall@{k}"] for k in KS],
                            round(r["rr"], 4), " ".join(r["ranked"][:5])])
    print(f"共 {len(queries)} 題；每題排名存在 {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
