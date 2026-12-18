"""
Script 26 — LoRA fine-tune Qwen3.5-4B (model demo trên Ollama) trên config `answers` của dataset QA.

Cùng dữ liệu với script 24 (câu trả lời Gemma-4-12B), sửa các thiếu sót của đợt Qwen2.5-3B:

1. Đợt trước chỉ train bằng prompt riêng của dataset (STUDENT_SYSTEM), trong khi app gọi model bằng
   SYSTEM_PROMPT + chunk dạng "[i] văn bản — điều ... (relevance: x)" của src/retrieval/generator.py.
   Đợt này mỗi record được gán cố định một trong hai kiểu prompt (≈ 50/50, theo băm item_id):
   "student" giữ so sánh được với đợt trước, "app" là đúng thứ model sẽ thấy khi Vinh chạy app.
   Prompt app được ĐỌC từ generator.py (ast, không import) nên sửa prompt bên đó không bị lệch ngầm.
2. Qwen3.5 có thinking: train ở dạng `enable_thinking=False` (assistant mở bằng `<think>\\n\\n</think>\\n\\n`),
   đúng cái Ollama render khi gọi `think=false`.
3. Vocab 248k: logits của 3.500 token ≈ 3,5 GB fp32. Chỉ tính logits ở vị trí có nhãn (logits_to_keep).
4. Model là VLM (Qwen3_5ForConditionalGeneration): LoRA chỉ gắn vào phần ngôn ngữ, vision giữ nguyên
   để model ghép lại vẫn dùng được ảnh như qwen3.5:4b gốc.

Cần <venv_ft> (torch CUDA) + `triton-windows`, `fla-core`, `flash-linear-attention` (cài --no-deps; không có
thì transformers rơi về đường PyTorch thuần: cùng kết quả nhưng 9,6 s/mẫu thay vì 2,6 s/mẫu). Đặt
TRITON_DEFAULT_FP_FUSION=1. `lms unload --all` và `ollama stop qwen3.5:4b` trước. Chạy từ backend/:

    <venv_ft>/Scripts/python.exe evol_instruct/scripts/26_finetune_qwen35.py --probe        # đo VRAM mẫu dài nhất
    <venv_ft>/Scripts/python.exe evol_instruct/scripts/26_finetune_qwen35.py --limit 40 --epochs 1 --out models/_tmp
    <venv_ft>/Scripts/python.exe evol_instruct/scripts/26_finetune_qwen35.py
"""

import argparse
import ast
import hashlib
import json
import os
import random
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = BACKEND_DIR / "data" / "qa_answers" / "final"
CONTEXTS_PATH = BACKEND_DIR / "data" / "qa_answers" / "contexts.jsonl"
GENERATOR_PATH = BACKEND_DIR / "src" / "retrieval" / "generator.py"
DEFAULT_OUT = BACKEND_DIR / "models" / "qa_student_qwen35_4b_lora"
BASE_MODEL = "Qwen/Qwen3.5-4B"
BLOCK_SEP = "\n\n---\n\n"

# Hậu tố _build_system_prompt(lang="vi", thinking=False) thêm vào SYSTEM_PROMPT — nằm trong thân hàm
# nên không đọc bằng ast được; load_app_prompts() kiểm tra nó còn y nguyên trong generator.py.
APP_VI_SUFFIX = ("\n\n## Quy tắc ngôn ngữ bắt buộc\n"
                 "Câu hỏi của người dùng là Tiếng Việt. BẮT BUỘC trả lời hoàn toàn bằng Tiếng Việt.")
APP_VI_SUFFIX_SRC = ('"\\n\\n## Quy tắc ngôn ngữ bắt buộc\\n"\n'
                     '                "Câu hỏi của người dùng là Tiếng Việt. BẮT BUỘC trả lời hoàn toàn bằng Tiếng Việt."')


def load_app_prompts() -> tuple[str, str]:
    """(system, user_template) đúng như generator.py dựng cho câu hỏi tiếng Việt, thinking=False."""
    src = GENERATOR_PATH.read_text(encoding="utf-8")
    consts = {}
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id in ("SYSTEM_PROMPT", "CONTEXT_TEMPLATE_VI"):
                consts[node.targets[0].id] = ast.literal_eval(node.value)
    assert set(consts) == {"SYSTEM_PROMPT", "CONTEXT_TEMPLATE_VI"}, "generator.py đổi tên hằng prompt"
    assert APP_VI_SUFFIX_SRC in src, "generator.py đổi hậu tố ngôn ngữ — cập nhật APP_VI_SUFFIX"
    return consts["SYSTEM_PROMPT"] + APP_VI_SUFFIX, consts["CONTEXT_TEMPLATE_VI"]


_CTX_SCORES: dict | None = None


def ctx_scores() -> dict:
    """item_id → {doc_id: điểm rerank} lúc retrieve (script 23) — dùng làm `relevance` thật."""
    global _CTX_SCORES
    if _CTX_SCORES is None:
        _CTX_SCORES = {}
        with open(CONTEXTS_PATH, encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                s = {r["source_doc_id"]: r["source_score"]}
                s.update({e["id"]: e["score"] for e in r.get("extra", [])})
                _CTX_SCORES[r["item_id"]] = s
    return _CTX_SCORES


RE_DIEU_NUM = re.compile(r"^Điều\s+(\d+[a-zđ]?)", re.IGNORECASE)


def app_context(record: dict) -> str:
    """Context của dataset → đúng bố cục Generator._build_context (header, nội dung, relevance, '---')."""
    blocks = record["context"].split(BLOCK_SEP)
    doc_ids = record["context_doc_ids"]
    assert len(blocks) == len(doc_ids), record["item_id"]
    scores = ctx_scores().get(record["item_id"], {})
    parts = []
    for i, (block, did) in enumerate(zip(blocks, doc_ids), start=1):
        title, _, body = block.strip().partition("\n")
        body = body.strip()
        m = RE_DIEU_NUM.match(body)
        header = f"[{i}] {title.strip()}" + (f" — {m.group(1)}" if m else "")
        parts.append(f"{header}\n{body}\n(relevance: {scores.get(did, 0.0):.3f})")
    return "\n\n---\n\n".join(parts)


def prompt_format(record: dict) -> str:
    """Gán cố định kiểu prompt cho record (không phụ thuộc thứ tự, seed hay máy)."""
    return "app" if hashlib.md5(record["item_id"].encode()).digest()[0] % 2 else "student"


def build_messages(record: dict, fmt: str) -> list[dict]:
    """Prompt cho train và script 27. fmt: 'student' (như script 24) hoặc 'app' (như generator.py)."""
    if fmt == "student":
        from config.qa_answer_prompts import STUDENT_SYSTEM, USER_TEMPLATE
        return [
            {"role": "system", "content": STUDENT_SYSTEM},
            {"role": "user", "content": USER_TEMPLATE.format(context=record["context"],
                                                             question=record["question"])},
        ]
    if fmt == "app":
        system, user_tpl = load_app_prompts()
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user_tpl.format(chunks=app_context(record), query=record["question"])},
        ]
    raise ValueError(fmt)


def load_split(name: str) -> list[dict]:
    with open(DATA_DIR / name, encoding="utf-8") as f:
        return json.load(f)


def lora_targets() -> str:
    # Regex khớp tên module đầy đủ: chỉ phần ngôn ngữ (bỏ vision tower và lm_head).
    names = "q_proj|k_proj|v_proj|o_proj|gate_proj|up_proj|down_proj|in_proj_qkv|in_proj_z|out_proj"
    return rf".*language_model\.layers\.\d+\.(self_attn|linear_attn|mlp)\.({names})"


def main():
    ap = argparse.ArgumentParser(description="LoRA fine-tune Qwen3.5-4B trên QA answers")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--base-model", default=BASE_MODEL)
    ap.add_argument("--epochs", type=float, default=2)
    ap.add_argument("--lr", type=float, default=2e-4)   # như script 24 (eval_loss còn giảm tới hết epoch 2)
    ap.add_argument("--lora-r", type=int, default=16)
    ap.add_argument("--lora-alpha", type=int, default=32)
    ap.add_argument("--max-len", type=int, default=4096)
    ap.add_argument("--save-steps", type=int, default=150, help="Lưu checkpoint + eval mỗi N bước")
    ap.add_argument("--resume", action="store_true", help="Chạy tiếp từ checkpoint mới nhất")
    ap.add_argument("--grad-accum", type=int, default=8)
    ap.add_argument("--eval-n", type=int, default=300, help="Số câu val dùng tính eval_loss")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--limit", type=int, default=0, help="Chỉ lấy N record train (chạy thử)")
    ap.add_argument("--probe", action="store_true", help="Chỉ chạy forward+backward mẫu dài nhất, in VRAM")
    ap.add_argument("--vram-frac", type=float, default=0.92)
    args = ap.parse_args()

    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import (AutoModelForImageTextToText, AutoTokenizer, EarlyStoppingCallback, Trainer,
                              TrainingArguments)

    if not torch.cuda.is_available():
        sys.exit("❌ Không thấy CUDA — chạy bằng <venv_ft> (torch CUDA).")

    train_recs = load_split("train.json")
    eval_recs = load_split("val.json")
    random.Random(args.seed).shuffle(train_recs)
    if args.limit:
        train_recs = train_recs[: args.limit]
    eval_recs = sorted(eval_recs, key=lambda r: r["item_id"])
    random.Random(args.seed).shuffle(eval_recs)
    eval_recs = eval_recs[: args.eval_n]
    print(f"Records: train {len(train_recs)} / eval {len(eval_recs)}", flush=True)

    tokenizer = AutoTokenizer.from_pretrained(args.base_model)
    end_tok = "<|im_end|>"
    end_id = tokenizer.convert_tokens_to_ids(end_tok)
    assert tokenizer.pad_token_id is not None and tokenizer.pad_token_id != end_id, "pad trùng token kết thúc"

    def encode(record):
        fmt = prompt_format(record)
        prompt_ids = tokenizer.apply_chat_template(build_messages(record, fmt), add_generation_prompt=True,
                                                   tokenize=True, enable_thinking=False)
        if not isinstance(prompt_ids, list):        # transformers 5: BatchEncoding
            prompt_ids = prompt_ids["input_ids"]
        answer_ids = tokenizer(record["answer"] + end_tok, add_special_tokens=False)["input_ids"]
        ids = prompt_ids + answer_ids
        if len(ids) > args.max_len:
            return None                              # cắt cụt câu trả lời là dạy sai, bỏ hẳn
        return {"input_ids": ids, "labels": [-100] * len(prompt_ids) + answer_ids, "fmt": fmt,
                "item_id": record["item_id"]}

    def encode_all(recs, name):
        out = [e for e in (encode(r) for r in recs) if e is not None]
        lens = sorted(len(e["input_ids"]) for e in out)
        n_app = sum(e["fmt"] == "app" for e in out)
        print(f"  {name}: {len(out)}/{len(recs)} (bỏ {len(recs) - len(out)} dài > {args.max_len}); "
              f"app {n_app} / student {len(out) - n_app}; token median {lens[len(lens) // 2] if lens else 0}, "
              f"max {lens[-1] if lens else 0}", flush=True)
        for e in out:
            del e["fmt"]
        return out

    train_ds = encode_all(train_recs, "train")
    eval_ds = encode_all(eval_recs, "eval")
    item_ids = [e.pop("item_id") for e in train_ds + eval_ds]
    for i, e in enumerate(train_ds + eval_ds):
        e["idx"] = i

    def collate(batch):
        width = max(len(b["input_ids"]) for b in batch)
        pad = tokenizer.pad_token_id
        return {
            "idx": torch.tensor([b["idx"] for b in batch]),
            "input_ids": torch.tensor([b["input_ids"] + [pad] * (width - len(b["input_ids"])) for b in batch]),
            "labels": torch.tensor([b["labels"] + [-100] * (width - len(b["labels"])) for b in batch]),
            "attention_mask": torch.tensor(
                [[1] * len(b["input_ids"]) + [0] * (width - len(b["input_ids"])) for b in batch]),
        }

    # Windows tràn VRAM sang RAM thay vì báo OOM (GPU 0%, máy treo) → chặn trần.
    torch.cuda.set_per_process_memory_fraction(args.vram_frac)

    model = AutoModelForImageTextToText.from_pretrained(args.base_model, dtype=torch.bfloat16,
                                                        device_map={"": 0})
    model.config.use_cache = False
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(
        r=args.lora_r, lora_alpha=args.lora_alpha, lora_dropout=0.05, bias="none",
        task_type="CAUSAL_LM", target_modules=lora_targets(),
    ))
    model.print_trainable_parameters()
    n_vision = sum(1 for n, p in model.named_parameters() if p.requires_grad and "visual" in n)
    assert n_vision == 0, f"LoRA lỡ gắn vào vision ({n_vision} tensor)"

    def label_loss(m, batch):
        """CE chỉ ở vị trí có nhãn: logits_to_keep = các vị trí đứng NGAY TRƯỚC token nhãn (batch 1)."""
        labels = batch["labels"]
        assert labels.shape[0] == 1, "label_loss giả định per_device batch = 1"
        tgt_pos = (labels[0] != -100).nonzero(as_tuple=True)[0]
        keep = tgt_pos - 1
        out = m(input_ids=batch["input_ids"], attention_mask=batch["attention_mask"],
                logits_to_keep=keep, use_cache=False)
        logits = out.logits[0].float()
        loss = torch.nn.functional.cross_entropy(logits, labels[0, tgt_pos])
        force = os.environ.get("FT_FORCE_NONFINITE_IDX")      # chỉ để kiểm thử nhánh bỏ gradient
        if force and "idx" in batch and int(batch["idx"][0]) == int(force):
            loss = loss * float("inf")
        return loss, out

    if args.probe:
        longest = max(train_ds + eval_ds, key=lambda e: len(e["input_ids"]))
        batch = {k: v.to(0) for k, v in collate([longest]).items()}
        torch.cuda.reset_peak_memory_stats()
        t0 = time.time()
        model.train()
        loss, _ = label_loss(model, batch)
        loss.backward()
        torch.cuda.synchronize()
        print(f"PROBE len={len(longest['input_ids'])} loss={loss.item():.4f} "
              f"peak={torch.cuda.max_memory_allocated() / 2**30:.2f} GiB "
              f"reserved={torch.cuda.max_memory_reserved() / 2**30:.2f} GiB t={time.time() - t0:.1f}s", flush=True)
        return

    # Lần chạy đầu: một batch quanh bước 271–280 cho grad_norm=inf → clip nhân inf·0 = NaN, phá hỏng
    # toàn bộ LoRA (loss 1e19 từ đó về sau). Kiểm tra sau MỖI mẫu: không hữu hạn thì xoá gradient đang
    # tích luỹ của bước đó, ghi mẫu ra file, đi tiếp. Quá MAX_SKIPS lần thì dừng — lỗi có tính hệ thống.
    trainable = [p for p in model.parameters() if p.requires_grad]
    bad_log = args.out / "nonfinite_samples.jsonl"
    max_skips = 20
    skips = {"n": 0}

    class LabelOnlyTrainer(Trainer):
        def compute_loss(self, model, inputs, return_outputs=False, num_items_in_batch=None):
            loss, out = label_loss(model, inputs)
            return (loss, out) if return_outputs else loss

        def training_step(self, model, inputs, num_items_in_batch=None):
            idx = inputs["idx"]
            loss = super().training_step(model, inputs, num_items_in_batch)
            grads = [p.grad for p in trainable if p.grad is not None]
            finite = bool(torch.isfinite(loss).all()) and (
                not grads or bool(torch.stack([torch.isfinite(g).all() for g in grads]).all()))
            if finite:
                return loss
            skips["n"] += 1
            for p in trainable:
                p.grad = None
            rec = {"step": self.state.global_step, "item_id": item_ids[int(idx[0])],
                   "len": int(inputs["input_ids"].shape[1]), "loss": float(loss.float().item())}
            print(f"⚠️ non-finite ở {rec} — bỏ gradient bước này ({skips['n']}/{max_skips})", flush=True)
            args.out.mkdir(parents=True, exist_ok=True)
            with open(bad_log, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if skips["n"] > max_skips:
                raise RuntimeError(f"Quá {max_skips} lần non-finite — dừng, xem {bad_log}")
            return torch.zeros_like(loss)

        def prediction_step(self, model, inputs, prediction_loss_only, ignore_keys=None):
            inputs = self._prepare_inputs(inputs)
            with torch.no_grad():
                loss, _ = label_loss(model, inputs)
            return loss.detach(), None, None

    training_args = TrainingArguments(
        output_dir=str(args.out / "checkpoints"),
        num_train_epochs=args.epochs,
        per_device_train_batch_size=1,
        per_device_eval_batch_size=1,
        gradient_accumulation_steps=args.grad_accum,
        learning_rate=args.lr,
        lr_scheduler_type="cosine",
        warmup_steps=0.03,
        logging_steps=10,
        # theo bước, không theo epoch: bị ngắt giữa chừng thì mất tối đa save_steps bước
        eval_strategy="steps",
        save_strategy="steps",
        eval_steps=args.save_steps,
        save_steps=args.save_steps,
        save_total_limit=2,
        load_best_model_at_end=True,
        metric_for_best_model="eval_loss",
        bf16=True,
        optim="adamw_torch_fused",
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        report_to=[],
        seed=args.seed,
        remove_unused_columns=False,
    )
    # Đợt Qwen2.5-3B: train_loss 0,10 vs eval_loss 0,25 ở epoch 2 → dừng sớm khi eval_loss hết giảm.
    trainer = LabelOnlyTrainer(model=model, args=training_args, train_dataset=train_ds, eval_dataset=eval_ds,
                               data_collator=collate, processing_class=tokenizer,
                               callbacks=[EarlyStoppingCallback(early_stopping_patience=3)])
    trainer.train(resume_from_checkpoint=True if args.resume else None)

    args.out.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(args.out)
    tokenizer.save_pretrained(args.out)
    metrics = trainer.evaluate()
    with open(args.out / "train_config.json", "w", encoding="utf-8") as f:
        json.dump({
            "base_model": args.base_model, "data": "data/qa_answers/final",
            "prompt_formats": "student/app ≈ 50/50 theo md5(item_id); enable_thinking=False",
            "n_train": len(train_ds), "n_eval": len(eval_ds), "epochs": args.epochs,
            "lr": args.lr, "lora_r": args.lora_r, "lora_alpha": args.lora_alpha,
            "lora_targets": lora_targets(), "max_len": args.max_len, "grad_accum": args.grad_accum,
            "seed": args.seed, "best_checkpoint": (Path(trainer.state.best_model_checkpoint).resolve().relative_to(BACKEND_DIR).as_posix()
                                                  if trainer.state.best_model_checkpoint else None),
            "eval_loss": metrics.get("eval_loss"), "log_history": trainer.state.log_history,
        }, f, ensure_ascii=False, indent=2)
    print(f"✅ Adapter → {args.out} | eval_loss={metrics.get('eval_loss'):.4f}", flush=True)


if __name__ == "__main__":
    main()
