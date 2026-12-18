"""
D4 — Đánh giá đồ thị hiệu lực trong Citation Verification (graph-guided repair).

Biến thể mới C6_superseded, dựng từ C0_original của bộ D1 (corruption_set.jsonl):
thay văn bản ĐÚNG trong trích dẫn đích bằng CHÍNH VĂN BẢN TIỀN NHIỆM của nó (văn bản
cũ mà văn bản đúng đã thay thế, ví dụ BLDS 2015 → BLDS 2005). Đây là lỗi "nhớ luật cũ".
Khác C4 (thay bằng văn bản hết hiệu lực NGẪU NHIÊN): ở C4 văn bản thay thế của văn bản
ngẫu nhiên không liên quan gì tới văn bản đúng, nên không đo được việc sửa.

Đáp án biết từ cách dựng: văn bản đúng = văn bản nguồn, Điều đúng = Điều nguồn.
Ghi ra FILE RIÊNG — corruption_set.jsonl và τ đã chọn không bị đụng tới.

Lệnh (chạy từ backend/):
    python scripts/citation_eval/04_graph_repair.py build     # dựng C6 (vài giây, không model)
    python scripts/citation_eval/04_graph_repair.py locate    # đo không cần LLM (CE trên GPU)

Đo `locate` (không LLM):
- detect   : verifier báo invalid + expired cho trích dẫn đích
- doc_hit  : văn bản đồ thị chọn (sau khi dò nội dung) == văn bản đúng
- dieu_hit : Điều dò được == Điều đúng
Đo `repair` (LLM Llama 8B qua LM Studio, như production), tập TEST, 2 × 2 cấu hình:
- ctx=in : context = Điều đúng + 2 Điều lân cận (cùng văn bản nguồn)
- ctx=out: context = chỉ 2 Điều lân cận — model trích luật cũ "từ trí nhớ", Điều đúng không có
- graph=0/1: repair như cũ / graph-guided repair
Metric trên câu trả lời CUỐI (bản sửa nếu được nhận, không thì bản gốc) và trên bản sửa thô:
fixed = có trích (văn bản đúng, Điều đúng) và không còn trích văn bản cũ.
    python scripts/citation_eval/04_graph_repair.py repair --limit 5 --workers 3   # chạy thử
    python scripts/citation_eval/04_graph_repair.py repair --workers 3             # phần còn lại

Chạy hai chế độ: `hint` (đưa số Điều cũ vào ứng viên — đúng như production) và `nohint`.
C6 giữ nguyên số Điều nên `hint` được lợi do cách dựng dữ liệu; số trung thực là `nohint`
(ngoài thực tế model trích luật cũ thì trích cả số Điều cũ, vd 604 thay vì 584).
"""

import argparse
import json
import random
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from loguru import logger

from config.settings import BASE_DIR, INDEXES_DIR
from src.verification.citation_index import CitationIndex
from src.verification.normalize import NON_ORIGINAL_LOAI
from src.verification.verifier import (
    _LOAI_FAMILY, CitationVerifier, VerificationReport, effect_of,
)

OUT_DIR = BASE_DIR / "data" / "citation_eval"
CACHE_DIR = OUT_DIR / "_cache"
SRC_SET = CACHE_DIR / "corruption_set.jsonl"
C6_SET = CACHE_DIR / "corruption_c6.jsonl"
LOCATE_CACHE = CACHE_DIR / "c6_locate.jsonl"
REPAIR_CACHE = CACHE_DIR / "c6_repair.jsonl"
EVOL_DIR = BASE_DIR / "data" / "evol_instruct" / "final"
RESULT_PATH = OUT_DIR / "graph_repair_eval.json"
SO_HIEU_OK = re.compile(r"\d+/\d{4}/[A-Z0-9Đ\-]+")


def read_jsonl(p: Path) -> list[dict]:
    """Bỏ qua dòng hỏng (dòng ghi dở khi tiến trình bị ngắt) thay vì làm lỗi cả lần chạy."""
    out = []
    for i, l in enumerate(open(p, encoding="utf-8")):
        try:
            out.append(json.loads(l))
        except json.JSONDecodeError:
            logger.warning(f"{p.name}: bỏ dòng hỏng {i + 1}")
    return out


def update_result(section: str, payload: dict) -> None:
    res = json.loads(RESULT_PATH.read_text(encoding="utf-8")) if RESULT_PATH.exists() else {}
    res[section] = payload
    RESULT_PATH.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")


def target_of(verifier: CitationVerifier, answer: str, start: int):
    """(Citation, CitationResult) của trích dẫn đích — khớp theo vị trí như D1."""
    cites = verifier.extractor.extract(answer)
    rep = verifier.verify(answer)
    for c, r in zip(cites, rep.citations):
        if c.start == start:
            return c, r
    return None, None


# ── build ────────────────────────────────────────────────────
def predecessors(index: CitationIndex, doc_id: str, loai: str) -> list:
    """Văn bản cũ đã bị `doc_id` thay thế, dùng được làm lỗi "nhớ luật cũ"."""
    rows = index._conn().execute(
        "SELECT old_id, kind FROM legal_edges WHERE new_id = ? AND kind IN ('replaced','expired_by')",
        (doc_id,)).fetchall()
    kinds = defaultdict(set)
    for old, kind in rows:
        kinds[old].add(kind)
    out = []
    fam = _LOAI_FAMILY.get(loai, loai)
    for old, ks in kinds.items():
        d = index.get_doc(old)
        if d is None or d.loai in NON_ORIGINAL_LOAI or effect_of(d.tinh_trang) != "expired":
            continue
        if not SO_HIEU_OK.fullmatch(d.so_hieu or ""):
            continue
        # số hiệu không được trùng văn bản CÒN hiệu lực cùng nhóm loại — nếu trùng, verifier
        # quy về văn bản còn hiệu lực và biến thể không còn là lỗi "hết hiệu lực" (như C4)
        same = [x for x in index.docs_by_so_hieu(d.so_hieu)
                if x.loai not in NON_ORIGINAL_LOAI
                and _LOAI_FAMILY.get(x.loai, x.loai) == _LOAI_FAMILY.get(d.loai, d.loai)]
        if any(effect_of(x.tinh_trang) != "expired" for x in same):
            continue
        out.append((d, "replaced" in ks, _LOAI_FAMILY.get(d.loai, d.loai) == fam))
    return out


def cmd_build(args):
    rng = random.Random(args.seed)
    index = CitationIndex(INDEXES_DIR / "citation_index.sqlite")
    if not index.has_edges():
        logger.error("Chỉ mục chưa có legal_edges. Chạy scripts/offline_rag/07_build_legal_edges.py trước.")
        sys.exit(1)
    verifier = CitationVerifier(index, scorer=None)
    rows = [r for r in read_jsonl(SRC_SET) if r["variant"] == "C0_original"]

    skip, out = Counter(), []
    for row in rows:
        preds = predecessors(index, row["src_doc_id"], row["src_loai"])
        if not preds:
            skip["no_predecessor"] += 1
            continue
        # ưu tiên cạnh "thay thế" rồi cùng nhóm loại; còn hoà thì chọn ngẫu nhiên có seed
        best = max((p[1], p[2]) for p in preds)
        pool = sorted((p for p in preds if (p[1], p[2]) == best), key=lambda p: p[0].doc_id)
        pred = rng.choice(pool)[0]

        c, _ = target_of(verifier, row["answer"], row["target_start"])
        if c is None or c.ref is None:
            skip["target_not_found"] += 1
            continue
        answer = row["answer"][:c.ref.start] + f"{pred.loai} số {pred.so_hieu}" + row["answer"][c.ref.end:]

        _, r = target_of(verifier, answer, row["target_start"])
        if r is None or r.doc_id != pred.doc_id:
            skip["corrupted_not_resolved_to_predecessor"] += 1
            continue
        out.append({**{k: row[k] for k in ("rec_id", "src_doc_id", "src_so_hieu", "src_loai",
                                           "src_dieu", "target_start", "khoan", "split")},
                    "variant": "C6_superseded", "expected": "invalid",
                    "pred_doc_id": pred.doc_id, "pred_so_hieu": pred.so_hieu, "pred_loai": pred.loai,
                    "answer": answer})

    C6_SET.parent.mkdir(parents=True, exist_ok=True)
    with open(C6_SET, "w", encoding="utf-8") as f:
        for o in out:
            f.write(json.dumps(o, ensure_ascii=False) + "\n")
    stats = {
        "n_c0_rows": len(rows), "n_c6": len(out), "skipped": dict(skip),
        "by_split": dict(Counter(o["split"] for o in out)),
        "n_source_docs": len({o["src_doc_id"] for o in out}),
        "n_predecessor_docs": len({o["pred_doc_id"] for o in out}),
        "seed": args.seed,
    }
    update_result("c6_build", stats)
    logger.info(json.dumps(stats, ensure_ascii=False, indent=2))


# ── locate (không LLM) ───────────────────────────────────────
def cmd_locate(args):
    from src.verification.repair import graph_hints
    from src.verification.verifier import CrossEncoderScorer

    rows = read_jsonl(C6_SET)
    done = {}
    if LOCATE_CACHE.exists() and not args.fresh:
        for o in read_jsonl(LOCATE_CACHE):
            done[(o["rec_id"], o["mode"])] = o
    index = CitationIndex(INDEXES_DIR / "citation_index.sqlite")
    scorer = CrossEncoderScorer.load()
    verifier = CitationVerifier(index, scorer=scorer, use_graph=True)

    t0, n_new = time.time(), 0
    with open(LOCATE_CACHE, "a" if done else "w", encoding="utf-8") as f:
        for i, row in enumerate(rows):
            _, r = target_of(verifier, row["answer"], row["target_start"])
            for mode in ("hint", "nohint"):
                if (row["rec_id"], mode) in done:
                    continue
                o = {"rec_id": row["rec_id"], "mode": mode, "split": row["split"]}
                o["detect"] = bool(r and r.status == "invalid" and "expired" in r.reasons)
                sup = r.superseded_by if r else None
                o["has_successor"] = bool(sup and sup.get("doc_id"))
                o["graph_top1"] = sup.get("doc_id") if o["has_successor"] else None
                o["n_candidates"] = 1 + len(sup.get("alternatives") or []) if o["has_successor"] else 0
                o["chosen_doc"] = o["chosen_dieu"] = o["ce"] = None
                if r is not None and o["has_successor"]:
                    _, extra = graph_hints(verifier, VerificationReport([r]),
                                           use_dieu_hint=(mode == "hint"))
                    if extra:
                        o["chosen_doc"], o["chosen_dieu"] = extra[0]["doc_id"], extra[0]["dieu"]
                        o["ce"] = extra[0]["ce_score"]
                o["doc_hit"] = o["chosen_doc"] == row["src_doc_id"]
                o["dieu_hit"] = o["doc_hit"] and str(o["chosen_dieu"]) == str(row["src_dieu"])
                o["top1_is_src"] = o["graph_top1"] == row["src_doc_id"]
                f.write(json.dumps(o, ensure_ascii=False) + "\n")
                n_new += 1
            f.flush()                               # ghi từng bản ghi: bị ngắt thì mất tối đa 1 dòng
            if (i + 1) % 50 == 0:
                logger.info(f"locate {i + 1}/{len(rows)} | {time.time() - t0:.0f}s")
    logger.info(f"locate xong: {n_new} dòng mới trong {time.time() - t0:.0f}s")
    summarize_locate()


def _rate(xs: list[bool]) -> dict:
    n = len(xs)
    return {"n": n, "k": sum(xs), "rate": round(sum(xs) / n, 4) if n else None}


def summarize_locate():
    res = read_jsonl(LOCATE_CACHE)
    out = {}
    for split in ("dev", "test"):
        for mode in ("hint", "nohint"):
            g = [o for o in res if o["split"] == split and o["mode"] == mode]
            if not g:
                continue
            out[f"{split}/{mode}"] = {
                "detect": _rate([o["detect"] for o in g]),
                "has_successor": _rate([o["has_successor"] for o in g]),
                "top1_is_src": _rate([o["top1_is_src"] for o in g]),
                "multi_candidate": _rate([o["n_candidates"] > 1 for o in g]),
                "abstain": _rate([o["has_successor"] and o["chosen_doc"] is None for o in g]),
                "doc_hit": _rate([o["doc_hit"] for o in g]),
                "dieu_hit": _rate([o["dieu_hit"] for o in g]),
                # trong số được gợi ý một Điều: gợi ý đúng bao nhiêu (độ chính xác của gợi ý)
                "dieu_precision_when_suggested": _rate([o["dieu_hit"] for o in g if o["chosen_doc"]]),
            }
    update_result("c6_locate", out)
    logger.info(json.dumps(out, ensure_ascii=False, indent=2))


# ── repair (LLM) ─────────────────────────────────────────────
def chunk_of(index: CitationIndex, doc_id: str, dieu: str):
    content = index.get_article(doc_id, str(dieu))
    if content is None:
        return None
    d = index.get_doc(doc_id)
    return {"chunk_id": f"{doc_id}_dieu_{dieu}", "doc_id": doc_id, "dieu": str(dieu), "content": content,
            "metadata": {"so_hieu": d.so_hieu, "loai_van_ban": d.loai, "title": d.title}}


def contexts_for(index: CitationIndex, row: dict) -> dict:
    """in = Điều đúng + 2 Điều lân cận; out = chỉ 2 Điều lân cận (cùng văn bản nguồn)."""
    n = int(re.match(r"\d+", str(row["src_dieu"])).group())
    nbs = []
    for dlt in (1, -1, 2, -2, 3, -3):
        if len(nbs) == 2:
            break
        ch = chunk_of(index, row["src_doc_id"], str(n + dlt)) if n + dlt > 0 else None
        if ch:
            nbs.append(ch)
    gold = chunk_of(index, row["src_doc_id"], row["src_dieu"])
    key = lambda c: int(re.match(r"\d+", c["dieu"]).group())
    return {"in": sorted(nbs + [gold], key=key), "out": sorted(nbs, key=key)}


def cite_metrics(mv: CitationVerifier, text: str, ctx: list, row: dict) -> dict:
    """Trích dẫn trong `text` quy về văn bản nào (verifier không CE — chỉ cần phần quy văn bản)."""
    if not text:
        return None
    cs = mv.verify(text, ctx).citations
    pairs = {(c.doc_id, str(c.dieu)) for c in cs}
    pred = any(c.doc_id == row["pred_doc_id"] for c in cs)
    src_doc = any(c.doc_id == row["src_doc_id"] for c in cs)
    src_dieu = (row["src_doc_id"], str(row["src_dieu"])) in pairs
    return {"n_cites": len(cs), "pred": pred, "src_doc": src_doc, "src_dieu": src_dieu,
            "fixed": src_dieu and not pred, "doc_fixed": src_doc and not pred}


def cmd_repair(args):
    import os
    import threading
    from concurrent.futures import ThreadPoolExecutor, as_completed

    os.environ["GEMINI_API_KEY"] = ""                 # đúng generator LM Studio của production
    import src.verification.repair as rp
    from config.settings import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL_NAME, ANSWER_TEMPERATURE, MAX_TOKENS
    from src.retrieval.generator import LegalGenerator
    from src.verification.verifier import CrossEncoderScorer

    index = CitationIndex(INDEXES_DIR / "citation_index.sqlite")
    ce, ce_lock, memo = CrossEncoderScorer.load(), threading.Lock(), {}

    def scorer(pairs):                                # GPU dùng chung giữa các luồng → khoá + nhớ
        with ce_lock:
            todo = [p for p in dict.fromkeys(pairs) if p not in memo]
            for p, sc in zip(todo, ce(todo)):
                memo[p] = sc
            return [memo[p] for p in pairs]

    pv = CitationVerifier(index, scorer=scorer, use_graph=True)   # production (repair)
    mv = CitationVerifier(index, scorer=None)                     # chỉ để đo trích dẫn
    gen = LegalGenerator(base_url=LLM_BASE_URL, api_key=LLM_API_KEY, model=LLM_MODEL_NAME,
                         temperature=ANSWER_TEMPERATURE, max_tokens=MAX_TOKENS,
                         gemini_api_key="", gemini_model=None, timeout=600.0)

    # giữ lại bản sửa THÔ (repair_answer chỉ trả bản cuối) — biến cục bộ theo luồng
    tl = threading.local()
    orig_call = rp._call_llm

    def capture(*a, **k):
        tl.raw = None
        tl.raw = orig_call(*a, **k)
        return tl.raw
    rp._call_llm = capture

    recs = {}
    for split in ("train", "val"):
        for r in json.loads((EVOL_DIR / f"{split}.json").read_text(encoding="utf-8")):
            recs[r["id"]] = r
    rows = [r for r in read_jsonl(C6_SET) if r["split"] == "test"]
    if args.limit:
        rows = rows[:args.limit]
    done = set()
    if REPAIR_CACHE.exists():
        done = {(o["rec_id"], o["ctx"], o["graph"]) for o in read_jsonl(REPAIR_CACHE)}

    def run(row, ctx_name, ctx, graph):
        rec = recs[row["rec_id"]]
        query = rec["instruction"] + (f"\n{rec['input']}" if rec.get("input") else "")
        t0 = time.time()
        report = pv.verify(row["answer"], ctx)
        tl.raw = None
        final, _, out = rp.repair_answer(pv, gen, query, row["answer"], ctx, report, use_graph=bool(graph))
        raw = tl.raw
        return {"rec_id": row["rec_id"], "src_doc_id": row["src_doc_id"], "ctx": ctx_name, "graph": graph,
                "seconds": round(time.time() - t0, 1), **{f"repair_{k}": v for k, v in out.__dict__.items()},
                "pre": cite_metrics(mv, row["answer"], ctx, row),
                "raw": cite_metrics(mv, raw, ctx, row), "final": cite_metrics(mv, final, ctx, row),
                "raw_text": raw}

    tasks = []
    for row in rows:
        ctxs = contexts_for(index, row)
        for ctx_name in ("out", "in"):
            for graph in (0, 1):
                if (row["rec_id"], ctx_name, graph) not in done:
                    tasks.append((row, ctx_name, ctxs[ctx_name], graph))
    logger.info(f"repair: {len(tasks)} lượt (đã có {len(done)}), {args.workers} luồng")
    w_lock, t0, n = threading.Lock(), time.time(), 0
    with open(REPAIR_CACHE, "a", encoding="utf-8") as f, ThreadPoolExecutor(args.workers) as pool:
        futs = [pool.submit(run, *t) for t in tasks]
        for fu in as_completed(futs):
            try:
                o = fu.result()
            except Exception as e:                    # một lượt lỗi không làm hỏng cả mẻ
                logger.warning(f"lượt lỗi: {type(e).__name__}: {e}")
                continue
            with w_lock:
                f.write(json.dumps(o, ensure_ascii=False) + "\n")
                f.flush()
                n += 1
            if n % 10 == 0 or n == len(tasks):
                el = time.time() - t0
                logger.info(f"repair {n}/{len(tasks)} | {el:.0f}s | ~{el / n * (len(tasks) - n) / 60:.0f} phút còn lại")
    summarize_repair()


def summarize_repair():
    res = [o for o in read_jsonl(REPAIR_CACHE)]
    out = {}
    for ctx in ("out", "in"):
        for graph in (0, 1):
            g = [o for o in res if o["ctx"] == ctx and o["graph"] == graph]
            if not g:
                continue
            fin = [o["final"] or {} for o in g]
            raw = [o["raw"] for o in g if o["raw"]]
            out[f"ctx={ctx}/graph={graph}"] = {
                "n": len(g),
                "attempted": _rate([o["repair_attempted"] for o in g]),
                "accepted": _rate([o["repair_accepted"] for o in g]),
                "final_fixed": _rate([x.get("fixed", False) for x in fin]),
                "final_doc_fixed": _rate([x.get("doc_fixed", False) for x in fin]),
                "final_still_cites_old": _rate([x.get("pred", False) for x in fin]),
                "final_no_citation": _rate([x.get("n_cites", 0) == 0 for x in fin]),
                "raw_fixed": _rate([x["fixed"] for x in raw]),
                "pre_fixed": _rate([(o["pre"] or {}).get("fixed", False) for o in g]),
                # tập con KHÓ: câu gốc chưa trích (văn bản đúng, Điều đúng) ở chỗ nào khác → repair
                # phải tự đưa trích dẫn đúng vào, không thể "sửa" bằng cách chỉ xoá tên luật cũ
                "hard_final_fixed": _rate([(o["final"] or {}).get("fixed", False) for o in g
                                           if not (o["pre"] or {}).get("src_dieu")]),
                "median_seconds": sorted(o["seconds"] for o in g)[len(g) // 2],
            }
        # so sánh cặp graph=1 vs graph=0 trên cùng bản ghi (McNemar + bootstrap theo văn bản nguồn)
        a = {o["rec_id"]: o for o in res if o["ctx"] == ctx and o["graph"] == 0}
        b = {o["rec_id"]: o for o in res if o["ctx"] == ctx and o["graph"] == 1}
        common = sorted(set(a) & set(b))
        for tag, keep in (("paired", lambda k: True),
                          ("paired_hard", lambda k: not (a[k]["pre"] or {}).get("src_dieu"))):
            sub_keys = [k for k in common if keep(k)]
            if sub_keys:
                out[f"ctx={ctx}/{tag}"] = _paired(a, b, sub_keys)
    update_result("c6_repair", out)
    logger.info(json.dumps(out, ensure_ascii=False, indent=2))


def _paired(a: dict, b: dict, common: list) -> dict:
    """graph=1 (b) vs graph=0 (a) trên cùng bản ghi: McNemar + bootstrap theo văn bản nguồn."""
    fx = lambda o: bool((o["final"] or {}).get("fixed"))
    only_g = sum(fx(b[k]) and not fx(a[k]) for k in common)
    only_n = sum(fx(a[k]) and not fx(b[k]) for k in common)
    groups = defaultdict(list)
    for k in common:
        groups[a[k]["src_doc_id"]].append(fx(b[k]) - fx(a[k]))
    rng, keys, diffs = random.Random(42), list(groups), []
    for _ in range(2000):
        smp = [x for g in (rng.choice(keys) for _ in keys) for x in groups[g]]
        diffs.append(sum(smp) / len(smp))
    diffs.sort()
    return {"n": len(common), "graph_only_fixed": only_g, "nograph_only_fixed": only_n,
            "diff_fixed": round(sum(fx(b[k]) - fx(a[k]) for k in common) / len(common), 4),
            "ci95_group_bootstrap": [round(diffs[50], 4), round(diffs[1949], 4)]}


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--seed", type=int, default=42)
    l = sub.add_parser("locate")
    l.add_argument("--fresh", action="store_true", help="bỏ cache, chạy lại từ đầu")
    rp_ = sub.add_parser("repair")
    rp_.add_argument("--limit", type=int, default=0, help="chỉ N bản ghi test đầu (chạy thử)")
    rp_.add_argument("--workers", type=int, default=3, help="số lượt gọi LLM song song (= --parallel của LM Studio)")
    sub.add_parser("summary")
    args = ap.parse_args()
    {"build": cmd_build, "locate": cmd_locate, "repair": cmd_repair,
     "summary": lambda a: (summarize_locate(), REPAIR_CACHE.exists() and summarize_repair())}[args.cmd](args)


if __name__ == "__main__":
    main()
