"""
Thêm đồ thị hiệu lực (bảng legal_edges) vào chỉ mục trích dẫn đã có.

Nguồn: config `relationships` của dataset HF (đọc từ cache HF_HOME, ~40 MB).
Chỉ thay bảng legal_edges; documents/articles/aliases giữ nguyên, nên các số đo
verifier đã có không đổi. Chạy lại bao nhiêu lần cũng được (bảng bị thay toàn bộ).

Chạy từ backend/ (khi backend KHÔNG chạy, vì backend giữ kết nối tới file này):
    python scripts/offline_rag/07_build_legal_edges.py
"""

import argparse
import json
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent.parent))

from loguru import logger

from config.settings import HF_DATASET_NAME, INDEXES_DIR
from src.verification.citation_index import CitationIndex
from src.verification.legal_graph import find_successor, write_edges


def load_relationships():
    from datasets import load_dataset

    logger.info(f"Đọc quan hệ: {HF_DATASET_NAME} (config=relationships)")
    ds = load_dataset(HF_DATASET_NAME, "relationships")
    split = ds[list(ds.keys())[0]]
    return zip(split["doc_id"], split["other_doc_id"], split["relationship"]), len(split)


def coverage(index_path: Path) -> dict:
    """Bao nhiêu văn bản hết hiệu lực tìm được văn bản thay thế dùng được cho repair."""
    from src.verification.normalize import NON_ORIGINAL_LOAI
    from src.verification.verifier import effect_of

    index = CitationIndex(index_path)
    rows = index._conn().execute("SELECT doc_id, loai, tinh_trang FROM documents").fetchall()
    expired = [(d, loai) for d, loai, tt in rows
               if effect_of(tt) == "expired" and loai not in NON_ORIGINAL_LOAI]
    found = repealed = 0
    for d, loai in expired:
        succ, rep = find_successor(index, d, loai)
        found += succ is not None
        repealed += succ is None and rep
    return {"expired_docs": len(expired), "with_successor": found, "repealed_only": repealed}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--index", type=Path, default=INDEXES_DIR / "citation_index.sqlite")
    ap.add_argument("--skip-coverage", action="store_true", help="bỏ bước đếm độ phủ (~1–2 phút)")
    args = ap.parse_args()
    if not args.index.exists():
        logger.error(f"Không thấy {args.index}. Chạy 06_build_citation_index.py trước.")
        sys.exit(1)

    t0 = time.time()
    rows, n_raw = load_relationships()
    conn = sqlite3.connect(args.index)
    try:
        with conn:                                   # một transaction: lỗi giữa chừng thì không đổi gì
            stats = write_edges(conn, rows)
            info = {"edges_built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "edges_source_rows": str(n_raw), **{k: str(v) for k, v in stats.items()}}
            conn.executemany("INSERT OR REPLACE INTO build_info VALUES (?, ?)", info.items())
    finally:
        conn.close()
    logger.info(f"Ghi legal_edges xong trong {time.time() - t0:.0f}s")
    logger.info(json.dumps(stats, ensure_ascii=False, indent=2))

    if not args.skip_coverage:
        t1 = time.time()
        cov = coverage(args.index)
        logger.info(f"Độ phủ ({time.time() - t1:.0f}s): {json.dumps(cov, ensure_ascii=False)}")


if __name__ == "__main__":
    main()
