"""
Script 19 — Thêm metric IR chuẩn (Recall@k, MRR@10, nDCG@k) cho RQ2/RQ3 và ablation retrieval.

Chỉ đọc cache của script 17 (`_cache/candidates.jsonl`, `rerank.jsonl`, `routing.json`) —
không gọi retriever/re-ranker/LLM, nên mọi chính sách được so trên ĐÚNG cùng output
retrieval như Table 6.2/6.3/6.7. Không ghi đè `retrieval_results.json`.

Quy ước (giống script 17): mỗi câu có MỘT Điều vàng; một chunk là "trúng" nếu thuộc
gold_map (84/6492 câu có 2 chunk vàng — văn bản không chia Điều, chunk nào cũng tính).
Độ liên quan nhị phân theo đơn vị Điều → chỉ lần trúng đầu tiên được tính:
    nDCG@k = 1 / log2(r + 1) nếu r ≤ k, ngược lại 0   (IDCG = 1)
    MRR@10 = 1 / r nếu r ≤ 10
Với pool n < k, xếp hạng chỉ có n phần tử (sau re-rank) → Recall@k = gold có trong pool.

Chạy từ backend/:
    python evol_instruct/scripts/19_retrieval_ir_metrics.py
"""

import importlib.util
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location("eval17", Path(__file__).with_name("17_eval_retrieval.py"))
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)

OUT_PATH = E.EVAL_DIR / "retrieval_ir_metrics.json"
KS = (1, 3, 5, 10, 20)
N_SMALL, N_LARGE = 10, 20                       # cấu hình production (Section 6.1)


def first_hit(ranked: list[str], gold: set) -> int | None:
    for i, cid in enumerate(ranked, 1):
        if cid in gold:
            return i
    return None


def metric_row(ranks: list) -> dict:
    n = len(ranks)
    out = {"n": n}
    for k in KS:
        out[f"R@{k}"] = round(sum(r is not None and r <= k for r in ranks) / n, 4)
    out["MRR@10"] = round(sum(1 / r for r in ranks if r and r <= 10) / n, 4)
    for k in (5, 10):
        out[f"nDCG@{k}"] = round(sum(1 / math.log2(r + 1) for r in ranks if r and r <= k) / n, 4)
    return out


def ndcg10(r):
    return 1 / math.log2(r + 1) if r and r <= 10 else 0.0


def main():
    items_list = E.load_items(None)
    items = {it["item_id"]: it for it in items_list}
    cands = {c["item_id"]: c for c in E.read_jsonl(E.CAND_PATH) if c["item_id"] in items}
    rerank = {r["item_id"]: r["scores"] for r in E.read_jsonl(E.RERANK_PATH) if r["item_id"] in items}
    routing = json.loads(E.ROUTING_PATH.read_text(encoding="utf-8"))
    ready = [it for it in items_list if it["item_id"] in cands and it["item_id"] in rerank]
    val = [it for it in ready if it["split"] == "val"]
    test = [it for it in ready if it["split"] == "test"]

    def ranked(it, n, use_rerank=True):
        c = cands[it["item_id"]]
        pool = E.rrf_pool(c["dense"], c["bm25"], n)
        if use_rerank:
            s = rerank[it["item_id"]]
            pool = sorted(pool, key=lambda x: s[x], reverse=True)
        return pool

    def rank(it, n, use_rerank=True):
        return first_hit(ranked(it, n, use_rerank), it["gold"])

    def table(rows, fn):
        return {lab: metric_row([fn(it) for it in rows if lab == "all" or it["label"] == lab])
                for lab in ("broad", "narrow", "all")}

    pick = {"broad": N_LARGE, "narrow": N_SMALL}
    policies = {
        "fixed_small": lambda it: rank(it, N_SMALL),
        "fixed_large": lambda it: rank(it, N_LARGE),
        "routing_q_tilde": lambda it: rank(it, pick[routing[it["item_id"]]["q_tilde"]]),
        "routing_q": lambda it: rank(it, pick[routing[it["item_id"]]["q"]]),
        "oracle": lambda it: rank(it, pick[it["label"]]),
    }
    ablation = {
        "bm25_only": lambda it: first_hit(cands[it["item_id"]]["bm25"], it["gold"]),
        "dense_only": lambda it: first_hit(cands[it["item_id"]]["dense"], it["gold"]),
        "hybrid_rrf": lambda it: rank(it, N_LARGE, use_rerank=False),
        "plus_rerank": lambda it: rank(it, N_LARGE),
        "plus_routing": policies["routing_q_tilde"],
    }

    res = {
        "note": "Đọc cache script 17; nDCG nhị phân theo Điều vàng (IDCG=1). Pool n<k: xếp hạng chỉ dài n.",
        "n_val": len(val), "n_test": len(test),
        "val_sweep": {str(n): table(val, lambda it, n=n: rank(it, n)) for n in E.POOL_GRID},
        "test_policies": {name: table(test, fn) for name, fn in policies.items()},
        "test_ablation": {name: table(test, fn) for name, fn in ablation.items()},
    }

    # Bootstrap nDCG@10 và R@10 so với fixed-large (cùng hàm script 17)
    sig = {}
    for name, fn in policies.items():
        if name == "fixed_large":
            continue
        sig[name] = {}
        for lab in ("broad", "narrow", "all"):
            sub = [it for it in test if lab == "all" or it["label"] == lab]
            a = [fn(it) for it in sub]
            b = [policies["fixed_large"](it) for it in sub]
            sig[name][lab] = {
                "p_nDCG@10": round(E.paired_bootstrap([ndcg10(r) for r in a], [ndcg10(r) for r in b], 10000), 4),
                "p_nDCG@5": round(E.paired_bootstrap(
                    [1 / math.log2(r + 1) if r and r <= 5 else 0.0 for r in a],
                    [1 / math.log2(r + 1) if r and r <= 5 else 0.0 for r in b], 10000), 4),
            }
    res["bootstrap_vs_fixed_large"] = sig

    # Ablation: mỗi hàng so với hàng ngay trước (thành phần thêm vào có giúp có ý nghĩa không)
    h5 = lambda r: float(bool(r) and r <= 5)
    abl_sig = {}
    for a, b in (("dense_only", "bm25_only"), ("hybrid_rrf", "dense_only"), ("plus_rerank", "hybrid_rrf")):
        abl_sig[f"{a}_vs_{b}"] = {}
        for lab in ("broad", "narrow", "all"):
            sub = [it for it in test if lab == "all" or it["label"] == lab]
            ra, rb = [ablation[a](it) for it in sub], [ablation[b](it) for it in sub]
            abl_sig[f"{a}_vs_{b}"][lab] = {
                "p_R@5": round(E.paired_bootstrap([h5(r) for r in ra], [h5(r) for r in rb], 10000), 4),
                "p_nDCG@10": round(E.paired_bootstrap([ndcg10(r) for r in ra], [ndcg10(r) for r in rb], 10000), 4)}
    res["ablation_bootstrap_vs_previous_row"] = abl_sig

    # RQ2: p (nDCG@5) của mỗi n so với n tốt nhất cùng nhãn trên val
    sweep_p = {}
    for lab in ("broad", "narrow"):
        sub = [it for it in val if it["label"] == lab]
        best = max(E.POOL_GRID, key=lambda n: res["val_sweep"][str(n)][lab]["nDCG@5"])
        nd = {n: [1 / math.log2(r + 1) if r and r <= 5 else 0.0 for r in (rank(it, n) for it in sub)]
              for n in E.POOL_GRID}
        sweep_p[lab] = {"best_by_nDCG@5": best,
                        **{str(n): round(E.paired_bootstrap(nd[n], nd[best], 10000), 4)
                           for n in E.POOL_GRID if n != best}}
    res["val_sweep_p_vs_best_nDCG@5"] = sweep_p

    # Kiểm tra khớp script 17: R@5 & MRR (cắt ở K=5) phải bằng retrieval_results.json
    old = json.loads(E.RESULT_PATH.read_text(encoding="utf-8"))
    mism = []
    for name in policies:
        for lab in ("broad", "narrow", "all"):
            if abs(old["test_main"][name][lab]["recall"] - res["test_policies"][name][lab]["R@5"]) > 1e-4:
                mism.append((name, lab))
    res["consistency_with_script17_R@5"] = "ok" if not mism else mism

    OUT_PATH.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("consistency_with_script17_R@5",)}, ensure_ascii=False))
    for sec in ("test_policies", "test_ablation"):
        print(f"\n== {sec}")
        for name, t in res[sec].items():
            print(f"{name:16s}", " | ".join(
                f"{lab}: R1 {t[lab]['R@1']:.3f} R5 {t[lab]['R@5']:.3f} R10 {t[lab]['R@10']:.3f} "
                f"MRR10 {t[lab]['MRR@10']:.3f} nD5 {t[lab]['nDCG@5']:.3f} nD10 {t[lab]['nDCG@10']:.3f}"
                for lab in ("broad", "narrow", "all")))
    print("\n== val sweep nDCG@5 / nDCG@10")
    for n, t in res["val_sweep"].items():
        print(n, {lab: (t[lab]["nDCG@5"], t[lab]["nDCG@10"]) for lab in ("broad", "narrow")})
    print(json.dumps(res["bootstrap_vs_fixed_large"], indent=1))
    print(json.dumps(res["val_sweep_p_vs_best_nDCG@5"], indent=1))


if __name__ == "__main__":
    main()
