"""
Baseline NLI kiểu ALCE cho bước kiểm nội dung (RQ4, Table 6.4–6.5).

ALCE (Gao et al., 2023) chấm "trích dẫn hỗ trợ nhận định" bằng một mô hình NLI: tiền đề =
đoạn được trích, giả thuyết = câu nhận định, hỗ trợ ⇔ tiền đề kéo theo giả thuyết. Ở đây
thay ĐÚNG MỘT thành phần của verifier — điểm cross-encoder (bge-reranker-large) — bằng
P(entailment) của một mô hình NLI đa ngôn ngữ, giữ nguyên mọi thứ khác:
    * cùng cặp (claim, các đoạn của Điều) như production (`article_segments`), lấy max;
    * cùng tiêu chí chọn ngưỡng trên DEV (báo nhầm ≤5%, kèm điểm balanced) — `pick_threshold`;
    * cùng hàm quyết định (`apply_ce_score`, `final_status`) — chạy TEST một lần.

Mô hình (đều được huấn luyện trên XNLI, có tiếng Việt):
    mdeberta     MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7
    xlmr_large   joeddav/xlm-roberta-large-xnli

Lệnh (chạy từ backend/, cần GPU):
    python scripts/citation_eval/05_nli_baseline.py score --model mdeberta
    python scripts/citation_eval/05_nli_baseline.py report
Kết quả: data/citation_eval/nli_baseline_eval.json
"""

import argparse
import csv
import importlib.util
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from loguru import logger

spec = importlib.util.spec_from_file_location("d2", Path(__file__).with_name("02_eval_verifier.py"))
D2 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(D2)

from config.settings import INDEXES_DIR
from src.verification.citation_index import CitationIndex
from src.verification.verifier import (CitationResult, CitationVerifier, Thresholds, apply_ce_score,
                                       article_segments, final_status)

OUT_DIR = D2.OUT_DIR
CACHE_DIR = D2.CACHE_DIR
RESULT_PATH = OUT_DIR / "nli_baseline_eval.json"
VER_PATH = CACHE_DIR / "real_verified.jsonl"
SHEET_DIR = OUT_DIR / "annotation"

NLI_MODELS = {
    "mdeberta": "MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7",
    "xlmr_large": "joeddav/xlm-roberta-large-xnli",
}


def cache_path(model: str) -> Path:
    return CACHE_DIR / f"nli_scores_{model}.jsonl"


def read_cache(model: str) -> dict:
    p = cache_path(model)
    if not p.exists():
        return {}
    return {d["key"]: d["score"] for d in map(json.loads, p.read_text(encoding="utf-8").splitlines())}


class NLIScorer:
    def __init__(self, name: str):
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        self.torch = torch
        self.tok = AutoTokenizer.from_pretrained(name)
        # DeBERTa-v3 tràn số ở fp16 → giữ fp32 cho mọi model (chỉ vài nghìn cặp)
        self.model = AutoModelForSequenceClassification.from_pretrained(name).cuda().eval()
        lab = {v.lower(): int(k) for k, v in self.model.config.id2label.items()}
        self.ent = next(i for l, i in lab.items() if l.startswith("entail"))
        logger.info(f"{name}: id2label={self.model.config.id2label} → entailment={self.ent}")

    def __call__(self, pairs, bs: int = 16):
        """pairs = [(premise=đoạn Điều, hypothesis=claim)] → P(entailment)."""
        out = []
        with self.torch.no_grad():
            for i in range(0, len(pairs), bs):
                p, h = zip(*pairs[i:i + bs])
                enc = self.tok(list(p), list(h), padding=True, truncation="only_first", max_length=512,
                               return_tensors="pt").to("cuda")
                prob = self.model(**enc).logits.float().softmax(-1)[:, self.ent]
                out += prob.tolist()
        return out


def key_of(claim, doc_id, dieu, khoan) -> str:
    return json.dumps([claim, doc_id, dieu, khoan], ensure_ascii=False)   # = D2.ce_key


def real_citations() -> list[tuple[str, int, dict]]:
    out = []
    for l in VER_PATH.read_text(encoding="utf-8").splitlines():
        r = json.loads(l)
        for i, c in enumerate((r.get("pre_report") or {}).get("citations", [])):
            out.append((r["item_id"], i, c))
    return out


def cmd_score(args):
    index = CitationIndex(INDEXES_DIR / "citation_index.sqlite")
    verifier = CitationVerifier(index, scorer=None)
    todo = {}
    # 1) bộ làm sai có kiểm soát — đúng tập cặp mà script 02 chấm CE
    for o in D2.cmd_structural(verifier, D2.load_rows()):
        r = o["res"]
        if r is None or r.exists is not True or not r.substantive or len(r.claim) < verifier.th.min_claim_chars:
            continue
        todo.setdefault(D2.ce_key(r), (r.claim, r.doc_id, r.dieu, r.khoan))
    # 2) trích dẫn trong câu trả lời thật đã qua bước nội dung (có ce_score)
    for _, _, c in real_citations():
        if c.get("ce_score") is not None and c.get("doc_id"):
            todo.setdefault(key_of(c["claim"], c["doc_id"], c["dieu"], c["khoan"]),
                            (c["claim"], c["doc_id"], c["dieu"], c["khoan"]))
    done = read_cache(args.model)
    keys = [k for k in todo if k not in done]
    logger.info(f"NLI {args.model}: {len(done)} đã có, {len(keys)} cần chấm")
    if not keys:
        return
    scorer = NLIScorer(NLI_MODELS[args.model])
    with open(cache_path(args.model), "a", encoding="utf-8") as f:
        for i in range(0, len(keys), 64):
            batch = keys[i:i + 64]
            pairs, owner = [], []
            for k in batch:
                claim, doc_id, dieu, khoan = todo[k]
                for seg in article_segments(index.get_article(doc_id, dieu), khoan):
                    pairs.append((seg, claim))
                    owner.append(k)
            best = defaultdict(float)
            for k, s in zip(owner, scorer(pairs)):
                best[k] = max(best[k], s)
            for k in batch:
                f.write(json.dumps({"key": k, "score": round(best[k], 6)}, ensure_ascii=False) + "\n")
            f.flush()
            logger.info(f"  {i + len(batch)}/{len(keys)}")


# ── báo cáo ───────────────────────────────────────────────────
def controlled_eval(data, scores: dict) -> dict:
    """Như D2.cmd_report nhưng điểm nội dung = `scores` (CE hoặc NLI)."""
    for o in data:
        r = o["res"]
        o["s"] = scores.get(D2.ce_key(r)) if r is not None else None
    dev = [(o["row"]["variant"], o["s"]) for o in data
           if o["row"]["split"] == "dev" and o["s"] is not None and o["res"].content is None
           and o["row"]["variant"] in ("C0_original", "C2_neighbor", "C3_far")]
    th5, thb = D2.pick_threshold(dev, max_fa=D2.MAX_FALSE_ALARM), D2.pick_threshold(dev)
    test = [o for o in data if o["row"]["split"] == "test"]
    sv = defaultdict(list)
    for o in test:
        if o["s"] is not None:
            sv[o["row"]["variant"]].append(o["s"])
    out = {"threshold_fa5": th5, "threshold_balanced": thb,
           "auc_test": {"C0_vs_C2": D2.auc(sv["C0_original"], sv["C2_neighbor"]),
                        "C0_vs_C3": D2.auc(sv["C0_original"], sv["C3_far"])}}
    for tag, th in (("fa5", th5), ("balanced", thb)):
        T = Thresholds(ce_high=th["tau"], ce_low=th["tau"])
        per = {}
        for v in D2.VARIANTS:
            its = [o for o in test if o["row"]["variant"] == v]
            st = ["lost" if o["res"] is None else D2.decide(o["res"], o["s"], T, True, True) for o in its]
            per[v] = round(sum(D2.outcome(v, s) for s in st) / len(its), 4)
        pos_v = ("C1_nonexistent", "C2_neighbor", "C3_far", "C4_expired")
        stat = lambda o: D2.decide(o["res"], o["s"], T, True, True) if o["res"] is not None else "lost"
        tp = sum(o["row"]["variant"] in pos_v and stat(o) == "invalid" for o in test)
        pos = sum(o["row"]["variant"] in pos_v for o in test)
        fp = sum(o["row"]["variant"] == "C0_original" and stat(o) == "invalid" for o in test)
        p, r = tp / (tp + fp), tp / pos
        out[tag] = {"per_variant_correct": per, "precision": round(p, 4), "recall": round(r, 4),
                    "f1": round(2 * p * r / (p + r), 4)}
    return out


def load_consensus() -> dict:
    """cid → {'overall': ok|bad, 'supports': Y|N|None, status, item_id, idx} (chỉ cid hai người đồng thuận)."""
    key = {k["cid"]: k for k in json.loads((SHEET_DIR / "annotation_key.json").read_text(encoding="utf-8"))["items"]}
    sheets = {}
    for who in ("annotator_A", "annotator_B"):
        with open(SHEET_DIR / f"sheet_{who}.csv", encoding="utf-8-sig") as f:
            sheets[who] = {r["cid"]: r for r in csv.DictReader(f)}
    norm = lambda v: {"TRUE": "Y", "FALSE": "N"}.get((v or "").strip().upper(), (v or "").strip().upper())
    cols = ("label_correct_document", "label_article_exists", "label_supports_claim")
    out = {}
    for cid, k in key.items():
        labs, sup = [], []
        for who in ("annotator_A", "annotator_B"):
            vals = [norm(sheets[who][cid][c]) for c in cols]
            labs.append(None if "" in vals or "?" in vals else ("bad" if "N" in vals else "ok"))
            sup.append(vals[2] if vals[2] in ("Y", "N") else None)
        out[cid] = {"overall": labs[0] if labs[0] and labs[0] == labs[1] else None,
                    "supports": sup[0] if sup[0] and sup[0] == sup[1] else None,
                    "status": k["status"], "item_id": k["item_id"], "idx": k["citation_index"]}
    return out


def real_eval(nli_scores: dict, tau_nli: float, tau_ce: float) -> dict:
    """D3: thay điểm CE bằng điểm NLI cho mọi trích dẫn đã qua bước nội dung, tính lại trạng thái."""
    cites = {(iid, i): c for iid, i, c in real_citations()}

    def status_with(c, score_fn, tau):
        r = CitationResult(**{k: v for k, v in c.items() if k in CitationResult.__dataclass_fields__})
        if c.get("ce_score") is not None:
            s = score_fn(c)
            if s is None:
                return c["status"]
            apply_ce_score(r, s, Thresholds(ce_high=tau, ce_low=tau))
        return final_status(r)

    ce_fn = lambda c: c["ce_score"]
    nli_fn = lambda c: nli_scores.get(key_of(c["claim"], c["doc_id"], c["dieu"], c["khoan"]))
    pop_ce = Counter(c["status"] for c in cites.values())
    recomputed_ce = Counter(status_with(c, ce_fn, tau_ce) for c in cites.values())
    pop_nli = Counter(status_with(c, nli_fn, tau_nli) for c in cites.values())

    cons = load_consensus()
    sampled = Counter(v["status"] for v in cons.values())
    w = {s: pop_ce[s] / sampled[s] for s in sampled}      # trọng số tầng theo trạng thái CE (cách lấy mẫu)
    res = {"n_citations": len(cites),
           "status_share_ce": {s: round(n / len(cites), 4) for s, n in pop_ce.items()},
           "status_share_ce_recomputed_check": {s: round(n / len(cites), 4) for s, n in recomputed_ce.items()},
           "status_share_nli": {s: round(n / len(cites), 4) for s, n in pop_nli.items()}}
    for tag, fn, tau in (("ce", ce_fn, tau_ce), ("nli", nli_fn, tau_nli)):
        agree = [(v["overall"], status_with(cites[(v["item_id"], v["idx"])], fn, tau), w[v["status"]])
                 for v in cons.values() if v["overall"]]
        tp = sum(h == "bad" and s == "invalid" for h, s, _ in agree)
        fp = sum(h == "ok" and s == "invalid" for h, s, _ in agree)
        fn_ = sum(h == "bad" and s != "invalid" for h, s, _ in agree)
        wtp = sum(x for h, s, x in agree if h == "bad" and s == "invalid")
        wfp = sum(x for h, s, x in agree if h == "ok" and s == "invalid")
        wfn = sum(x for h, s, x in agree if h == "bad" and s != "invalid")
        res[tag] = {"n_consensus": len(agree), "tp": tp, "fp": fp, "fn": fn_,
                    "confusion": dict(Counter(f"{h}->{s}" for h, s, _ in agree)),
                    "precision_sample": round(tp / (tp + fp), 4) if tp + fp else None,
                    "recall_sample": round(tp / (tp + fn_), 4) if tp + fn_ else None,
                    "precision_weighted": round(wtp / (wtp + wfp), 4) if wtp + wfp else None,
                    "recall_weighted": round(wtp / (wtp + wfn), 4) if wtp + wfn else None}
    # AUC không phụ thuộc ngưỡng: điểm nội dung vs nhãn "hỗ trợ nhận định" đồng thuận
    sup = [(v["supports"], cites[(v["item_id"], v["idx"])]) for v in cons.values() if v["supports"]]
    sup = [(y, c) for y, c in sup if c.get("ce_score") is not None and nli_fn(c) is not None]
    res["auc_supports_label"] = {
        "n": len(sup), "n_Y": sum(y == "Y" for y, _ in sup),
        "ce": D2.auc([c["ce_score"] for y, c in sup if y == "Y"], [c["ce_score"] for y, c in sup if y == "N"]),
        "nli": D2.auc([nli_fn(c) for y, c in sup if y == "Y"], [nli_fn(c) for y, c in sup if y == "N"]),
    }
    return res


def mcnemar(a: list[bool], b: list[bool]) -> dict:
    """McNemar chính xác (nhị thức) cho hai bộ chấm trên CÙNG các ca; a/b = xử lý đúng ca đó."""
    from scipy.stats import binomtest
    only_a = sum(x and not y for x, y in zip(a, b))
    only_b = sum(y and not x for x, y in zip(a, b))
    p = binomtest(only_a, only_a + only_b, 0.5).pvalue if only_a + only_b else 1.0
    return {"only_first_correct": only_a, "only_second_correct": only_b, "p": float(f"{p:.3g}")}


def significance(data, ce: dict, nli: dict, tau_ce: float, tau_nli: float) -> dict:
    """CE so với NLI trên bộ làm sai (TEST): McNemar theo biến thể + CI95 của chênh F1
    (bootstrap theo văn bản nguồn, như D2). D3: McNemar trên các trích dẫn người gán nhãn
    đồng thuận là sai."""
    import random
    test = [o for o in data if o["row"]["split"] == "test"]
    var = [o["row"]["variant"] for o in test]

    def outcomes(scores, tau):
        T = Thresholds(ce_high=tau, ce_low=tau)
        return [D2.outcome(o["row"]["variant"], "lost" if o["res"] is None else
                           D2.decide(o["res"], scores.get(D2.ce_key(o["res"])), T, True, True)) for o in test]

    a, b = outcomes(ce, tau_ce), outcomes(nli, tau_nli)
    pos_v = ("C1_nonexistent", "C2_neighbor", "C3_far", "C4_expired")

    def f1(out, idx):
        tp = sum(out[i] for i in idx if var[i] in pos_v)
        fp = sum(not out[i] for i in idx if var[i] == "C0_original")
        n_pos = sum(var[i] in pos_v for i in idx)
        return 2 * tp / (2 * tp + fp + (n_pos - tp)) if tp else 0.0

    groups = defaultdict(list)
    for i, o in enumerate(test):
        groups[o["row"]["src_doc_id"]].append(i)
    gl, rng, diffs = list(groups), random.Random(42), []
    for _ in range(2000):
        idx = [i for g in (rng.choice(gl) for _ in gl) for i in groups[g]]
        diffs.append(f1(a, idx) - f1(b, idx))
    diffs.sort()
    out = {"controlled_mcnemar": {v: mcnemar([a[i] for i in range(len(test)) if var[i] == v],
                                             [b[i] for i in range(len(test)) if var[i] == v])
                                  for v in ("C0_original", "C2_neighbor", "C3_far")},
           "controlled_f1_diff_ce_minus_nli": {"diff": round(f1(a, range(len(test))) - f1(b, range(len(test))), 4),
                                               "ci95": [round(diffs[50], 4), round(diffs[1949], 4)]}}
    # D3 — cùng cách tính lại trạng thái như real_eval
    cites = {(iid, i): c for iid, i, c in real_citations()}

    def is_invalid(c, s, tau):
        r = CitationResult(**{k: v for k, v in c.items() if k in CitationResult.__dataclass_fields__})
        if c.get("ce_score") is not None and s is not None:
            apply_ce_score(r, s, Thresholds(ce_high=tau, ce_low=tau))
        return final_status(r) == "invalid"

    bad = [cites[(v["item_id"], v["idx"])] for v in load_consensus().values() if v["overall"] == "bad"]
    out["real_bad_citations_mcnemar"] = mcnemar(
        [is_invalid(c, c.get("ce_score"), tau_ce) for c in bad],
        [is_invalid(c, nli.get(key_of(c["claim"], c["doc_id"], c["dieu"], c["khoan"])), tau_nli) for c in bad])
    out["note"] = "first = cross-encoder, second = NLI; 'correct' = verifier xử lý đúng ca (D2.outcome) / gắn invalid (D3)."
    return out


def cmd_report(args):
    index = CitationIndex(INDEXES_DIR / "citation_index.sqlite")
    data = D2.cmd_structural(CitationVerifier(index, scorer=None), D2.load_rows())
    ce = {}
    for l in D2.CE_CACHE.read_text(encoding="utf-8").splitlines():
        d = json.loads(l)
        ce[d["key"]] = d["score"]
    tau_ce = json.loads((OUT_DIR / "verifier_eval.json").read_text(encoding="utf-8"))["threshold_from_dev"]["tau"]
    result = {"note": "Baseline NLI kiểu ALCE: chỉ thay điểm CE bằng P(entailment); ngưỡng chọn trên dev "
                      "cùng tiêu chí (báo nhầm ≤5%), test chạy một lần. D3: thay điểm cho mọi trích dẫn "
                      "đã qua bước nội dung; trọng số tầng theo trạng thái CE (cách lấy mẫu phiếu).",
              "cross_encoder": controlled_eval(data, ce)}
    for m, name in NLI_MODELS.items():
        s = read_cache(m)
        if not s:
            continue
        ctl = controlled_eval(data, s)
        result[m] = {"model": name, "controlled": ctl,
                     "real_answers": real_eval(s, ctl["threshold_fa5"]["tau"], tau_ce),
                     "significance_vs_ce": significance(data, ce, s, tau_ce, ctl["threshold_fa5"]["tau"])}
    RESULT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("score")
    s.add_argument("--model", choices=list(NLI_MODELS), required=True)
    sub.add_parser("report")
    args = ap.parse_args()
    {"score": cmd_score, "report": cmd_report}[args.cmd](args)


if __name__ == "__main__":
    main()
