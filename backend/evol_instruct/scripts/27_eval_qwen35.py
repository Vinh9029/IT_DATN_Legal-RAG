"""
Script 27 — Đánh giá Qwen3.5-4B fine-tune (script 26) đúng như lúc chạy thật: qua Ollama, bản Q4_K_M, think=false.

Cùng 210 câu test của script 25 (data/qa_answers/eval/eval_ids.json) để so được với đợt Qwen2.5-3B.
Sửa các thiếu sót của đợt trước:
- Có mốc few-shot (bài học script 20/21: fine-tune ≈ few-shot) chứ không chỉ base zero-shot.
- Đo trên CẢ HAI kiểu prompt: "student" (prompt dataset) và "app" (prompt thật của generator.py).
- Thêm thước đo khách quan: lẫn chữ Hán, lộ thẻ <think>, độ phủ Điều so với teacher.
- Judge chấm hai thứ tự, báo riêng từng judge; judge Gemma là teacher nên thiên vị văn phong fine-tune.

Hệ thống (tên → model Ollama):
    base   qwen3.5:4b                (model demo hiện tại)
    ft     qwen3.5-legal:4b          (adapter script 26, ghép + lượng tử Q4_K_M)
    fewshot  qwen3.5:4b + 3 ví dụ train (một ví dụ mỗi kiểu câu hỏi), chỉ chạy với prompt student

Lệnh (chạy từ backend/, python của venv/ hoặc venv_ft đều được — chỉ cần `requests`/`openai`):
    python evol_instruct/scripts/27_eval_qwen35.py gen --system base --fmt app
    python evol_instruct/scripts/27_eval_qwen35.py gen --system fewshot --fmt student
    python evol_instruct/scripts/27_eval_qwen35.py metrics
    python evol_instruct/scripts/27_eval_qwen35.py judge --a ft_app --b base_app --judge google/gemma-4-12b-qat

Mọi output ghi append theo item_id → chạy lại là tiếp tục.
"""

import argparse
import collections
import importlib.util
import json
import os
import random
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from config.qa_answer_prompts import style_key  # noqa: E402


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "evol_instruct" / "scripts" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ft26 = _load("ft26", "26_finetune_qwen35.py")
ev25 = _load("ev25", "25_eval_qa_student.py")

EVAL_DIR = ROOT / "data" / "qa_answers" / "eval_qwen35"
OLLAMA_URL = "http://localhost:11434"
LMS_URL = os.environ.get("LMS_URL", "http://localhost:1234/v1")
SYSTEMS = {"base": "qwen3.5:4b", "fewshot": "qwen3.5:4b", "ft": "qwen3.5-legal:4b"}
# Giống generator.py (_iter_ollama_events, think=False) trừ temperature: 0 để chạy lại ra cùng kết quả.
# Tham số mặc định của Modelfile (presence_penalty, top_k...) để nguyên: ft dùng y bộ của qwen3.5:4b.
GEN_OPTIONS = {"temperature": 0, "repeat_penalty": 1.1, "num_predict": 1500, "num_ctx": 16384, "seed": 42}


def eval_items() -> list[dict]:
    return ev25.eval_items()


def out_path(run: str) -> Path:
    return EVAL_DIR / f"outputs_{run}.jsonl"


def read_outputs(run: str) -> dict:
    """run = '<system>_<fmt>' của script này, hoặc tên hệ thống của script 25 (teacher, qwen3b_ft, ...)."""
    p = out_path(run)
    if not p.exists():
        return ev25.read_outputs(run)
    out = {}
    for line in open(p, encoding="utf-8"):
        try:
            r = json.loads(line)
            out[r["item_id"]] = r["answer"]
        except (json.JSONDecodeError, KeyError):
            pass
    return out


def fewshot_examples(k_per_style: int = 1, seed: int = 42) -> list[dict]:
    """Một ví dụ train mỗi kiểu câu hỏi, context ngắn để prompt không quá dài."""
    train = ft26.load_split("train.json")
    groups = collections.defaultdict(list)
    for r in train:
        if len(r["context"]) <= 2500 and r["answer_level"] == "full":
            groups[style_key(r["final_label"], r["narrow_mode"])].append(r)
    rng = random.Random(seed)
    return [ex for g in sorted(groups) for ex in rng.sample(sorted(groups[g], key=lambda r: r["item_id"]), k_per_style)]


def build_messages(record: dict, system: str, fmt: str) -> list[dict]:
    msgs = ft26.build_messages(record, fmt)
    if system == "fewshot":
        demo = []
        for ex in fewshot_examples():
            ex_msgs = ft26.build_messages(ex, fmt)
            demo += [ex_msgs[1], {"role": "assistant", "content": ex["answer"]}]
        msgs = [msgs[0]] + demo + msgs[1:]
    return msgs


def cmd_gen(args):
    import requests
    run = f"{args.system}_{args.fmt}"
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    done = read_outputs(run) if out_path(run).exists() else {}
    todo = [r for r in eval_items() if r["item_id"] not in done]
    if args.limit:
        todo = todo[: args.limit]
    model = SYSTEMS[args.system]
    opts = dict(GEN_OPTIONS)
    if args.system == "fewshot":
        opts["num_ctx"] = 24576                      # 3 ví dụ ≈ +6k token
    print(f"{run} ({model}): còn {len(todo)} câu", flush=True)
    t0 = time.time()
    for n, r in enumerate(todo, 1):
        body = {"model": model, "messages": build_messages(r, args.system, args.fmt), "stream": False,
                "think": False, "options": opts, "keep_alive": "10m"}
        resp = requests.post(f"{OLLAMA_URL}/api/chat", json=body, timeout=900)
        resp.raise_for_status()
        j = resp.json()
        with open(out_path(run), "a", encoding="utf-8") as f:
            f.write(json.dumps({"item_id": r["item_id"], "answer": (j["message"].get("content") or "").strip(),
                                "thinking": j["message"].get("thinking"),
                                "truncated": j.get("done_reason") == "length",
                                "prompt_tokens": j.get("prompt_eval_count"), "gen_tokens": j.get("eval_count")},
                               ensure_ascii=False) + "\n")
        if n % 10 == 0 or n == len(todo):
            print(f"  {n}/{len(todo)} — {(time.time() - t0) / n:.1f}s/câu", flush=True)


# ── Thước đo khách quan ──────────────────────────────────────────────────────

RE_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
RE_THINK = re.compile(r"</?think>", re.IGNORECASE)


def objective(answer: str, item: dict) -> dict:
    o = ev25.objective(answer, item)
    teacher_cites = set(ev25.RE_DIEU.findall(item["answer"]))
    cited = set(ev25.RE_DIEU.findall(answer))
    o.update({
        "cjk": bool(RE_CJK.search(answer)),
        "think_leak": bool(RE_THINK.search(answer)),
        "empty": not answer.strip(),
        # độ phủ Điều: trong các Điều teacher trích, câu trả lời có trích bao nhiêu (None nếu teacher không trích)
        "teacher_recall": (len(cited & teacher_cites) / len(teacher_cites)) if teacher_cites else None,
    })
    return o


def truncated_ids(run: str) -> set:
    p = out_path(run)
    if not p.exists():
        return set()
    return {json.loads(l)["item_id"] for l in open(p, encoding="utf-8") if json.loads(l).get("truncated")}


def cmd_metrics(args):
    items = {r["item_id"]: r for r in eval_items()}
    runs = args.runs or sorted(p.stem[len("outputs_"):] for p in EVAL_DIR.glob("outputs_*.jsonl"))
    runs = ["teacher"] + [r for r in runs if r != "teacher"] + [r for r in args.extra if r not in runs]
    rows = []
    for run in runs:
        outs = read_outputs(run)
        trunc = truncated_ids(run)
        agg = collections.defaultdict(list)
        for iid, ans in outs.items():
            if iid in items:
                o = objective(ans, items[iid])
                o["truncated"] = iid in trunc
                for g in ("all", o["group"]):
                    agg[g].append(o)
        for g in sorted(agg):
            L = agg[g]
            rec = [o["teacher_recall"] for o in L if o["teacher_recall"] is not None]
            pct = lambda key: round(100 * sum(bool(o[key]) for o in L) / len(L), 1)  # noqa: E731
            rows.append({
                "run": run, "group": g, "n": len(L),
                "outside_ctx_%": pct("outside"), "style_ok_%": pct("style_ok"), "loop_%": pct("loop"),
                "no_cite_%": round(100 * sum(o["cites"] == 0 for o in L) / len(L), 1),
                "teacher_dieu_recall": round(sum(rec) / len(rec), 3) if rec else None,
                "cjk_%": pct("cjk"), "think_leak_%": pct("think_leak"), "empty_%": pct("empty"),
                "truncated_%": pct("truncated"), "words": round(sum(o["words"] for o in L) / len(L)),
            })
    cols = list(rows[0])
    print(" | ".join(cols))
    for r in rows:
        if r["group"] == "all" or args.groups:
            print(" | ".join(str(r[c]) for c in cols))
    (EVAL_DIR / "metrics.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


# ── Judge so cặp (prompt + cách tổng hợp của script 25) ──────────────────────

def cmd_judge(args):
    import openai
    items = {r["item_id"]: r for r in eval_items()}
    A, B = read_outputs(args.a), read_outputs(args.b)
    tag = f"{args.a}__vs__{args.b}__{args.judge.replace('/', '_')}"
    path = EVAL_DIR / f"judge_{tag}.jsonl"
    done = set()
    if path.exists():
        done = {(json.loads(l)["item_id"], json.loads(l)["order"]) for l in open(path, encoding="utf-8")}
    client = openai.OpenAI(base_url=LMS_URL, api_key="lm-studio", timeout=900, max_retries=1)
    ids = [i for i in items if i in A and i in B]
    if args.limit:
        ids = ids[: args.limit]
    t0 = time.time()
    for n, iid in enumerate(ids, 1):
        it = items[iid]
        for order in ("ab", "ba"):
            if (iid, order) in done:
                continue
            first, second = (A[iid], B[iid]) if order == "ab" else (B[iid], A[iid])
            msgs = [{"role": "system", "content": ev25.JUDGE_SYSTEM},
                    {"role": "user", "content": ev25.JUDGE_USER.format(context=it["context"], question=it["question"],
                                                                       a=first, b=second)}]
            try:
                resp = client.chat.completions.create(model=args.judge, messages=msgs, temperature=0.0,
                                                      max_tokens=args.max_tokens,
                                                      extra_body={"reasoning_effort": "none"})
                txt = resp.choices[0].message.content or ""
                m = re.search(r'"winner"\s*:\s*"(A|B|tie)"', txt)
                w = m.group(1) if m else None
            except Exception as e:                      # noqa: BLE001
                txt, w = f"{type(e).__name__}: {e}", None
            win = None if w is None else ("tie" if w == "tie" else ("a" if (w == "A") == (order == "ab") else "b"))
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"item_id": iid, "order": order, "raw": txt[:400], "win": win},
                                   ensure_ascii=False) + "\n")
        if n % 10 == 0:
            print(f"  {n}/{len(ids)} — {(time.time() - t0) / n:.1f}s/câu", flush=True)
    ev25.summarize_judge(path, args.a, args.b, items)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("gen")
    p.add_argument("--system", required=True, choices=sorted(SYSTEMS))
    p.add_argument("--fmt", required=True, choices=["student", "app"])
    p.add_argument("--limit", type=int, default=0)
    p = sub.add_parser("metrics")
    p.add_argument("--runs", nargs="*", default=None)
    p.add_argument("--extra", nargs="*", default=["qwen3b_ft", "llama8b"], help="Hệ thống của script 25 để so")
    p.add_argument("--groups", action="store_true", help="In cả từng nhóm câu hỏi")
    p = sub.add_parser("judge")
    p.add_argument("--a", required=True); p.add_argument("--b", required=True); p.add_argument("--judge", required=True)
    p.add_argument("--limit", type=int, default=0); p.add_argument("--max-tokens", type=int, default=300)
    args = ap.parse_args()
    {"gen": cmd_gen, "metrics": cmd_metrics, "judge": cmd_judge}[args.cmd](args)


if __name__ == "__main__":
    main()
