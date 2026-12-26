"""
Script 18 — Baseline họ BERT cho bộ phân loại specificity (RQ1, Table 6.1).

So PhoBERT + LoRA (script 13) với cách làm chuẩn của phân loại văn bản: fine-tune TOÀN BỘ
encoder đa ngôn ngữ và tiếng Việt trên CÙNG split, CÙNG seed, CÙNG cách chọn checkpoint
(macro-F1 trên val, early stopping 2 epoch, tối đa 5 epoch, batch hiệu dụng 32, max 256 token).

    mbert        google-bert/bert-base-multilingual-cased   văn bản thô
    xlmr         FacebookAI/xlm-roberta-base                văn bản thô
    phobert_full vinai/phobert-base-v2                      tách từ underthesea (như script 13)
    phobert_lora vinai/phobert-base-v2 + LoRA               đúng cấu hình script 13 (r=16, α=32, q/v, lr 2e-4)

Learning rate 2e-5 cho full fine-tune (mức chuẩn BERT-base), 2e-4 cho LoRA như script 13. Không
lưu trọng số — chỉ lưu kết quả (phobert_lora KHÔNG ghi đè models/routing_classifier). Ngoài test
gốc, đo thêm trên câu đã qua rewriter (cache script 17) để xem lệch nhãn do rewriter có phải
riêng của PhoBERT + LoRA không.

Nhiều seed (`--seeds 42 43 44`): mỗi model chạy lại với từng seed (thứ tự batch, khởi tạo head,
dropout; split dữ liệu KHÔNG đổi) → khoá "multi_seed" trong file kết quả. Kết quả seed 42 của
full fine-tune nằm ở khoá gốc của model.

Chạy từ backend/ (cần GPU):
    python evol_instruct/scripts/18_bert_baselines.py                 # cả ba
    python evol_instruct/scripts/18_bert_baselines.py --models xlmr
    python evol_instruct/scripts/18_bert_baselines.py --models phobert_lora mbert xlmr phobert_full --seeds 42 43 44
    (vinai/phobert-base-v2 nay là gated repo trên HF → đặt HF_HUB_OFFLINE=1 nếu đã có trong cache)
    python evol_instruct/scripts/18_bert_baselines.py --limit 200 --epochs 1   # chạy thử
"""

import argparse
import json
import random
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import numpy as np
import torch
from sklearn.metrics import accuracy_score, f1_score
from torch.utils.data import Dataset
from transformers import (AutoModelForSequenceClassification, AutoTokenizer, DataCollatorWithPadding,
                          EarlyStoppingCallback, Trainer, TrainingArguments)

from evol_instruct.src.qa_specificity.routing_classifier import segment_vi

DATA_DIR = ROOT / "data" / "qa_pairs" / "final"
EVAL_DIR = ROOT / "data" / "qa_pairs" / "eval"
CKPT_DIR = EVAL_DIR / "_cache" / "bert_ckpt"
REWRITE_PATH = EVAL_DIR / "_cache" / "rewrites.jsonl"
OUT_PATH = EVAL_DIR / "classifier_bert_baselines.json"

MODELS = {
    "mbert": ("google-bert/bert-base-multilingual-cased", False),
    "xlmr": ("FacebookAI/xlm-roberta-base", False),
    "phobert_full": ("vinai/phobert-base-v2", True),
    "phobert_lora": ("vinai/phobert-base-v2", True),
}
LR = {"phobert_lora": 2e-4}
LABEL2ID = {"broad": 0, "narrow": 1}
SEED, MAX_LEN = 42, 256                 # SEED: chỉ để lấy mẫu --limit (split cố định sẵn)


def label_of(r):
    return r.get("final_label") or r.get("judge_label") or r.get("specificity")


def mode_of(r):
    return (r.get("metadata") or {}).get("narrow_mode", "?")


def load_split(split, limit=None):
    rows = [r for r in json.loads((DATA_DIR / f"{split}.json").read_text(encoding="utf-8"))
            if label_of(r) in LABEL2ID]
    if limit:
        rows = random.Random(SEED).sample(rows, min(limit, len(rows)))
    return rows


class DS(Dataset):
    def __init__(self, texts, labels, tok, segment):
        texts = [segment_vi(t) if segment else t for t in texts]
        self.enc = tok(texts, max_length=MAX_LEN, truncation=True, padding=False)
        self.labels = labels
        self.n_trunc = sum(len(x) >= MAX_LEN for x in self.enc["input_ids"])

    def __len__(self):
        return len(self.labels)

    def __getitem__(self, i):
        d = {k: torch.tensor(v[i]) for k, v in self.enc.items()}
        d["labels"] = torch.tensor(self.labels[i], dtype=torch.long)
        return d


def compute_metrics(p):
    logits, labels = p
    pred = np.argmax(logits, axis=-1)
    return {"f1_macro": f1_score(labels, pred, average="macro"), "accuracy": accuracy_score(labels, pred)}


def report(rows, y_true, y_pred):
    y_true, y_pred = np.asarray(y_true), np.asarray(y_pred)
    modes = np.asarray([mode_of(r) for r in rows], dtype=object)
    out = {"n": int(len(y_true)), "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
           "f1_macro": round(float(f1_score(y_true, y_pred, average="macro")), 4),
           "errors": int((y_true != y_pred).sum()), "by_mode": {}}
    for m in sorted(set(modes)):
        k = modes == m
        out["by_mode"][m] = {"n": int(k.sum()), "accuracy": round(float(accuracy_score(y_true[k], y_pred[k])), 4)}
    return out


def run_one(key, args, data, rewrites, seed=SEED):
    name, segment = MODELS[key]
    lr = LR.get(key, args.lr)
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    tok = AutoTokenizer.from_pretrained(name, use_fast=not name.startswith("vinai/phobert"))
    model = AutoModelForSequenceClassification.from_pretrained(
        name, num_labels=2, id2label={0: "broad", 1: "narrow"}, label2id=LABEL2ID)
    if key == "phobert_lora":
        from peft import LoraConfig, TaskType, get_peft_model
        model = get_peft_model(model, LoraConfig(task_type=TaskType.SEQ_CLS, r=16, lora_alpha=32,
                                                 lora_dropout=0.1, target_modules=["query", "value"],
                                                 bias="none"))
    n_train = sum(p.numel() for p in model.parameters() if p.requires_grad)
    n_all = sum(p.numel() for p in model.parameters())
    ds = {s: DS([r["question"] for r in rows], [LABEL2ID[label_of(r)] for r in rows], tok, segment)
          for s, rows in data.items()}
    out_dir = CKPT_DIR / f"{key}_{seed}"
    targs = TrainingArguments(
        output_dir=str(out_dir), num_train_epochs=args.epochs,
        per_device_train_batch_size=16, per_device_eval_batch_size=64, gradient_accumulation_steps=2,
        learning_rate=lr, weight_decay=0.01, warmup_steps=0.1, lr_scheduler_type="cosine",
        fp16=torch.cuda.is_available(), eval_strategy="epoch", save_strategy="epoch",
        load_best_model_at_end=True, metric_for_best_model="f1_macro", greater_is_better=True,
        save_total_limit=1, logging_steps=50, report_to="none", seed=seed, dataloader_num_workers=0,
    )
    trainer = Trainer(model=model, args=targs, train_dataset=ds["train"], eval_dataset=ds["val"],
                      processing_class=tok, data_collator=DataCollatorWithPadding(tok),
                      compute_metrics=compute_metrics,
                      callbacks=[EarlyStoppingCallback(early_stopping_patience=2)])
    t0 = time.time()
    trainer.train()
    train_s = time.time() - t0
    res = {"base_model": name, "segmented": segment, "lr": lr, "seed": seed,
           "trainable_params": n_train, "total_params": n_all,
           "epochs_run": round(float(trainer.state.epoch or 0), 2),
           "best_val_f1": round(float(trainer.state.best_metric or 0), 4),
           "train_seconds": round(train_s), "n_truncated": {s: d.n_trunc for s, d in ds.items()}}
    for s in ("val", "test"):
        p = trainer.predict(ds[s])
        res[s] = report(data[s], p.label_ids, np.argmax(p.predictions, axis=-1))

    # Câu đã qua rewriter (942 câu test có gold trong KB) — giả định rewriter giữ nguyên specificity
    rw = [r for r in data["test"] if r["item_id"] in rewrites]
    if rw:
        d = DS([rewrites[r["item_id"]] for r in rw], [LABEL2ID[label_of(r)] for r in rw], tok, segment)
        p = trainer.predict(d)
        pred = np.argmax(p.predictions, axis=-1)
        rep = report(rw, p.label_ids, pred)
        rep["broad_to_narrow"] = int(((p.label_ids == 0) & (pred == 1)).sum())
        rep["narrow_to_broad"] = int(((p.label_ids == 1) & (pred == 0)).sum())
        res["test_rewritten"] = rep
    shutil.rmtree(out_dir, ignore_errors=True)
    del trainer, model
    torch.cuda.empty_cache()
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=list(MODELS), choices=list(MODELS))
    ap.add_argument("--epochs", type=int, default=5)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--seeds", type=int, nargs="+", default=None,
                    help="chạy nhiều seed → khoá multi_seed (mặc định: chỉ seed 42, ghi khoá gốc)")
    args = ap.parse_args()
    assert torch.cuda.is_available(), "Cần GPU (venv/ có torch CUDA)"

    data = {s: load_split(s, args.limit) for s in ("train", "val", "test")}
    rewrites = {}
    if REWRITE_PATH.exists():
        from config.settings import LLM_MODEL_NAME
        for l in REWRITE_PATH.read_text(encoding="utf-8").splitlines():
            d = json.loads(l)
            if d.get("model") == LLM_MODEL_NAME:
                rewrites[d["item_id"]] = d["evolved"]

    results = json.loads(OUT_PATH.read_text(encoding="utf-8")) if OUT_PATH.exists() and not args.limit else {}
    for key in args.models:
        for seed in (args.seeds or [SEED]):
            print(f"===== {key} seed {seed} =====", flush=True)
            r = run_one(key, args, data, rewrites, seed)
            if args.seeds:
                results.setdefault("multi_seed", {}).setdefault(key, {})[str(seed)] = r
            else:
                results[key] = r
            print(f"{key}/{seed}: test acc {r['test']['accuracy']} {r['test']['by_mode']} | "
                  f"rewritten {r.get('test_rewritten', {}).get('accuracy')} | {r['train_seconds']}s", flush=True)
            if not args.limit:
                OUT_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
