"""
Script 28 — Ghép LoRA của script 26 vào Qwen3.5-4B rồi tạo model Ollama `qwen3.5-legal:4b` (Q4_K_M).

Ghép thẳng trên file safetensors gốc (W += alpha/r · B·A, từng shard) thay vì load bằng transformers rồi
save_pretrained: checkpoint gốc còn `mtp.*` (multi-token prediction) mà transformers bỏ khi load, và tên
khoá có thể bị đổi khi lưu. Ghép kiểu này giữ nguyên tên + mọi tensor khác (vision, mtp), nên thư mục ra
có đúng định dạng của bản HF gốc — thứ `ollama create` nhận. RAM đỉnh ≈ 1 shard (~5,3 GB), không cần GPU.

Bước `ollama`: GGUF text Q4_K_M (llama.cpp) + projector ảnh lấy lại từ qwen3.5:4b; Modelfile chép
RENDERER/PARSER/PARAMETER của qwen3.5:4b để ft chạy y tham số model demo (xem script 27).

Chạy từ backend/ (HF_HOME trỏ tới cache có Qwen/Qwen3.5-4B; LLAMA_CPP_DIR = repo llama.cpp,
LLAMA_QUANTIZE = file llama-quantize của bản build llama.cpp; <venv_ft> = venv có torch CUDA của máy chạy):
    <venv_ft>/Scripts/python.exe evol_instruct/scripts/28_export_qwen35_ollama.py merge
    <venv_ft>/Scripts/python.exe evol_instruct/scripts/28_export_qwen35_ollama.py ollama
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_ADAPTER = BACKEND_DIR / "models" / "qa_student_qwen35_4b_lora"
DEFAULT_MERGED = BACKEND_DIR / "models" / "qwen35_4b_legal_merged"
BASE_MODEL = "Qwen/Qwen3.5-4B"
OLLAMA_NAME = "qwen3.5-legal:4b"
OLLAMA_BASE = "qwen3.5:4b"
COPY_FILES = ["config.json", "chat_template.jinja", "tokenizer.json", "tokenizer_config.json", "vocab.json",
              "merges.txt", "preprocessor_config.json", "video_preprocessor_config.json",
              "model.safetensors.index.json", "LICENSE"]
PEFT_PREFIX = "base_model.model."


def merge(adapter: Path, out: Path, base_model: str):
    import torch
    from huggingface_hub import snapshot_download
    from safetensors import safe_open
    from safetensors.torch import save_file

    cfg = json.loads((adapter / "adapter_config.json").read_text(encoding="utf-8"))
    assert cfg["peft_type"] == "LORA" and not cfg.get("use_dora") and not cfg.get("use_rslora"), cfg
    assert not cfg.get("rank_pattern") and not cfg.get("alpha_pattern"), "chưa hỗ trợ rank/alpha riêng từng lớp"
    scale = cfg["lora_alpha"] / cfg["r"]

    # LoRA: tên gốc (không .weight) → (A, B)
    lora = {}
    with safe_open(str(adapter / "adapter_model.safetensors"), "pt") as f:
        for k in f.keys():
            assert k.startswith(PEFT_PREFIX) and k.endswith((".lora_A.weight", ".lora_B.weight")), k
            name, ab = k[len(PEFT_PREFIX):].rsplit(".lora_", 1)
            lora.setdefault(name, {})[ab[0]] = f.get_tensor(k)
    assert all(set(v) == {"A", "B"} for v in lora.values())
    print(f"Adapter: {len(lora)} module LoRA, r={cfg['r']}, alpha={cfg['lora_alpha']}, scale={scale}")

    src = Path(snapshot_download(base_model, local_files_only=True))
    index = json.loads((src / "model.safetensors.index.json").read_text(encoding="utf-8"))
    missing = [n for n in lora if f"{n}.weight" not in index["weight_map"]]
    assert not missing, f"Module LoRA không có trong base: {missing[:5]}"

    out.mkdir(parents=True, exist_ok=True)
    done = set()
    for shard in sorted(set(index["weight_map"].values())):
        tensors = {}
        with safe_open(str(src / shard), "pt") as f:
            meta = f.metadata() or {"format": "pt"}
            for k in f.keys():
                w = f.get_tensor(k)
                name = k[:-len(".weight")] if k.endswith(".weight") else None
                if name in lora:
                    a, b = lora[name]["A"].float(), lora[name]["B"].float()
                    assert w.shape == (b.shape[0], a.shape[1]), (k, w.shape, a.shape, b.shape)
                    w = (w.float() + scale * (b @ a)).to(w.dtype)
                    done.add(name)
                tensors[k] = w
        save_file(tensors, str(out / shard), metadata=meta)
        print(f"  {shard}: {len(tensors)} tensor")
        del tensors
    assert done == set(lora), f"{len(set(lora) - done)} module LoRA chưa được ghép"

    for name in COPY_FILES:
        if (src / name).exists():
            shutil.copy2(src / name, out / name)
    (out / "merge_info.json").write_text(json.dumps({
        "base_model": base_model, "adapter": adapter.resolve().relative_to(BACKEND_DIR).as_posix(),
        "lora_r": cfg["r"], "lora_alpha": cfg["lora_alpha"], "merged_modules": len(done),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✅ Đã ghép {len(done)} module → {out}")


def gguf_arch(path: Path) -> str:
    """general.architecture của file GGUF (đọc header, không cần thư viện gguf)."""
    import struct
    with open(path, "rb") as f:
        assert f.read(4) == b"GGUF", f"Không phải GGUF: {path}"
        f.read(4 + 8)
        n_kv = struct.unpack("<Q", f.read(8))[0]
        for _ in range(n_kv):
            key = f.read(struct.unpack("<Q", f.read(8))[0]).decode()
            vtype = struct.unpack("<I", f.read(4))[0]
            if key == "general.architecture" and vtype == 8:
                return f.read(struct.unpack("<Q", f.read(8))[0]).decode()
            break   # general.architecture luôn là khoá đầu tiên do convert_hf_to_gguf ghi
    return ""


GGML_TYPES = {0: "f32", 1: "f16", 8: "q8_0", 10: "q2_k", 11: "q3_k", 12: "q4_k", 13: "q5_k", 14: "q6_k", 30: "bf16"}


def gguf_tensors(path: Path) -> dict[str, tuple[tuple[int, ...], int]]:
    """{tên tensor: (shape, ggml type id)} của file GGUF (đọc header)."""
    import struct
    sizes = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
    with open(path, "rb") as f:
        assert f.read(4) == b"GGUF", path
        f.read(4)
        n_t, n_kv = struct.unpack("<QQ", f.read(16))

        def rstr():
            return f.read(struct.unpack("<Q", f.read(8))[0])

        def skip(t):
            if t == 8:
                rstr()
            elif t == 9:
                at, n = struct.unpack("<IQ", f.read(12))
                for _ in range(n):
                    skip(at)
            else:
                f.read(sizes[t])
        for _ in range(n_kv):
            rstr()
            skip(struct.unpack("<I", f.read(4))[0])
        out = {}
        for _ in range(n_t):
            name = rstr().decode()
            nd = struct.unpack("<I", f.read(4))[0]
            shape = struct.unpack(f"<{nd}Q", f.read(8 * nd))
            while len(shape) > 1 and shape[-1] == 1:   # llama-quantize mới ghi đủ 4 chiều (đệm 1)
                shape = shape[:-1]
            out[name] = (shape, struct.unpack("<I", f.read(4))[0])
            f.read(8)
        return out


def base_text_blob(base: str = OLLAMA_BASE) -> Path:
    froms, _ = base_modelfile(base)
    ref = [p for p in froms if gguf_arch(p) == "qwen35"]
    assert len(ref) == 1, froms
    return ref[0]


def assert_layout_like_base(path: Path, base: str = OLLAMA_BASE, same_types: bool = False):
    """Tên + shape tensor (và kiểu lượng tử nếu same_types) phải y blob text của model Ollama gốc."""
    a, b = gguf_tensors(base_text_blob(base)), gguf_tensors(path)
    k = slice(None) if same_types else slice(0, 1)
    diff = sorted(set(a) ^ set(b)) + [(n, a[n], b[n]) for n in a if n in b and a[n][k] != b[n][k]]
    assert not diff, f"GGUF khác {base}: {diff[:10]}"
    print(f"Khớp {base}: {len(b)} tensor" + (" (cả kiểu lượng tử)" if same_types else ""))


def base_tensor_type_file(dst: Path, base: str = OLLAMA_BASE) -> Path:
    """--tensor-type-file chép đúng kiểu lượng tử TỪNG tensor của blob gốc: llama-quantize mới chọn kiểu
    khác (ssm_alpha/beta Q8_0→Q4_K, vài attn_qkv Q4_K→Q6_K…) → ft và base lệch cả phần lượng tử."""
    lines = [f"^{re.escape(n)}$={GGML_TYPES[t]}" for n, (_, t) in gguf_tensors(base_text_blob(base)).items()
             if GGML_TYPES[t] not in ("f32", "f16", "bf16")]
    dst.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dst


def base_modelfile(base: str) -> tuple[list[Path], list[str]]:
    """(các FROM blob, các dòng RENDERER/PARSER/PARAMETER) của model Ollama gốc."""
    mf = subprocess.run(["ollama", "show", base, "--modelfile"], capture_output=True, text=True,
                        encoding="utf-8", check=True).stdout
    froms = [Path(ln[5:].strip()) for ln in mf.splitlines() if ln.startswith("FROM ")]
    keep = [ln for ln in mf.splitlines() if ln.startswith(("RENDERER ", "PARSER ", "PARAMETER "))]
    assert any(ln.startswith("RENDERER ") for ln in keep), f"{base} không còn RENDERER?"
    return froms, keep


def to_gguf(merged: Path, llama_cpp: Path, quantize_bin: str, quant: str) -> Path:
    """Merged HF → GGUF bf16 (convert_hf_to_gguf.py, chỉ phần text) → lượng tử bằng llama-quantize.

    Ollama 0.40 trên Windows không import được safetensors (đường đó cần MLX) và đã bỏ ADAPTER LoRA,
    nên phải tự làm GGUF — đúng cách blob text của qwen3.5:4b được tạo (arch qwen35, Q4_K_M, không có mtp).
    """
    bf16 = merged / "gguf" / "text-bf16.gguf"
    out = merged / "gguf" / f"text-{quant.upper()}.gguf"
    bf16.parent.mkdir(exist_ok=True)
    if out.exists():                       # đã lượng tử xong (bf16 có thể đã bị xoá cho nhẹ ổ)
        assert_layout_like_base(out, same_types=True)
        return out
    if not bf16.exists():
        # llama.cpp mới gộp attn_qkv+attn_gate → attn_qkv_gate, ssm_beta+ssm_alpha → ssm_beta_alpha và thêm
        # tensor MTP (nextn); Ollama 0.40 đọc layout cũ (đúng như blob qwen3.5:4b) → tắt gộp + --no-mtp.
        conv = llama_cpp / "convert_hf_to_gguf.py"
        code = ("import runpy, sys\n"
                f"sys.path[:0] = [{str(llama_cpp)!r}, {str(llama_cpp / 'gguf-py')!r}]\n"
                "import conversion.qwen as q\n"
                "for c in vars(q).values():\n"
                "    if isinstance(c, type) and getattr(c, '_SHARED_INPUT_MERGES', ()):\n"
                "        c._SHARED_INPUT_MERGES = ()\n"
                f"sys.argv = [{str(conv)!r}] + sys.argv[1:]\n"
                f"runpy.run_path({str(conv)!r}, run_name='__main__')\n")
        subprocess.run([sys.executable, "-c", code, str(merged), "--no-mtp",
                        "--outtype", "bf16", "--outfile", str(bf16)], check=True)
    assert_layout_like_base(bf16)
    if not out.exists():
        types = base_tensor_type_file(bf16.parent / "tensor_types.txt")
        subprocess.run([quantize_bin, "--tensor-type-file", str(types), str(bf16), str(out), quant.upper()],
                       check=True)
    assert_layout_like_base(out, same_types=True)
    return out


def create_ollama(merged: Path, name: str, base: str, quant: str, llama_cpp: Path, quantize_bin: str):
    assert (merged / "merge_info.json").exists(), f"Chưa merge: {merged}"
    text = to_gguf(merged, llama_cpp, quantize_bin, quant)
    froms, params = base_modelfile(base)
    # Vision không bị fine-tune → dùng lại đúng blob projector của model gốc, chép vào cạnh Modelfile để
    # Modelfile chỉ dùng đường dẫn tương đối (thư mục gguf/ mang sang máy khác là `ollama create` được ngay).
    proj = [p for p in froms if gguf_arch(p) == "clip"]
    assert len(proj) == 1, f"Không tìm thấy projector trong {froms}"
    proj_local = text.parent / "mmproj-F16.gguf"
    if not proj_local.exists() or proj_local.stat().st_size != proj[0].stat().st_size:
        shutil.copy2(proj[0], proj_local)
    mf = merged / "gguf" / "Modelfile"
    mf.write_text(f"FROM ./{text.name}\nFROM ./{proj_local.name}\n" + "\n".join(params) + "\n", encoding="utf-8")
    print(mf.read_text(encoding="utf-8"))
    subprocess.run(["ollama", "create", name, "-f", "Modelfile"], cwd=mf.parent, check=True)
    print(f"✅ ollama: {name}")


def main():
    ap = argparse.ArgumentParser(description="Ghép LoRA Qwen3.5-4B + tạo model Ollama")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("merge")
    p.add_argument("--adapter", type=Path, default=DEFAULT_ADAPTER)
    p.add_argument("--out", type=Path, default=DEFAULT_MERGED)
    p.add_argument("--base-model", default=BASE_MODEL)
    p = sub.add_parser("ollama")
    p.add_argument("--merged", type=Path, default=DEFAULT_MERGED)
    p.add_argument("--name", default=OLLAMA_NAME)
    p.add_argument("--base", default=OLLAMA_BASE)
    p.add_argument("--quant", default="Q4_K_M", help="Như qwen3.5:4b (file_type 15)")
    p.add_argument("--llama-cpp", type=Path, default=os.environ.get("LLAMA_CPP_DIR"),
                   help="Thư mục repo llama.cpp (có convert_hf_to_gguf.py); hoặc env LLAMA_CPP_DIR")
    p.add_argument("--quantize-bin", default=os.environ.get("LLAMA_QUANTIZE", "llama-quantize"),
                   help="Đường dẫn llama-quantize; hoặc env LLAMA_QUANTIZE")
    args = ap.parse_args()
    if args.cmd == "merge":
        merge(args.adapter, args.out, args.base_model)
    else:
        assert args.llama_cpp, "Cần --llama-cpp hoặc LLAMA_CPP_DIR"
        create_ollama(args.merged, args.name, args.base, args.quant, args.llama_cpp, args.quantize_bin)


if __name__ == "__main__":
    sys.exit(main())
