"""
Đồ thị hiệu lực giữa các văn bản (thay thế / bãi bỏ / sửa đổi / hợp nhất) cho Stage 6.

Nguồn: config `relationships` của dataset HF (~1 triệu dòng). Mỗi loại quan hệ được
chuẩn hoá về MỘT chiều duy nhất: văn bản CŨ → văn bản MỚI. Hướng của từng loại được
kiểm bằng dữ liệu (so ngày ban hành hai đầu cạnh, 99–100% nhất quán): với "Thay thế"
thì `doc_id` là văn bản mới, còn với "Văn bản quy định hết hiệu lực" thì `doc_id` là
văn bản cũ — đọc nhầm chiều là gợi ý ngược (luật mới → luật cũ).

Không dùng: "Căn cứ", "Dẫn chiếu", "Hướng dẫn…" — không nói gì về hiệu lực.

Bảng `legal_edges` nằm trong citation_index.sqlite (cùng chỗ với documents/articles
mà verifier đang dùng). Chỉ mục cũ chưa có bảng này vẫn chạy bình thường: mọi tra cứu
trả về rỗng.
"""

import math
import re
import sqlite3
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Iterable, Iterator, Optional

# relationship → (doc_id là văn bản cũ hay mới, loại cạnh)
#   "new": doc_id là văn bản MỚI, other_doc_id là văn bản cũ
#   "old": doc_id là văn bản CŨ,  other_doc_id là văn bản mới
EDGE_MAP: dict[str, tuple[str, str]] = {
    "Thay thế":                             ("new", "replaced"),
    "Văn bản quy định hết hiệu lực":        ("old", "expired_by"),
    "Văn bản hết hiệu lực":                 ("new", "expired_by"),
    "Bãi bỏ":                               ("new", "repealed"),
    "Sửa đổi, bổ sung":                     ("new", "amended"),
    "Văn bản sửa đổi":                      ("old", "amended"),
    "Văn bản được sửa đổi":                 ("new", "amended"),
    "Văn bản bổ sung":                      ("old", "amended"),
    "Văn bản được bổ sung":                 ("new", "amended"),
    "Văn bản quy định hết hiệu lực 1 phần": ("old", "partial_expired"),
    "Văn bản bị hết hiệu lực 1 phần":       ("new", "partial_expired"),
    "Hợp nhất":                             ("new", "consolidated"),
}

EDGE_KINDS = ("replaced", "expired_by", "repealed", "amended", "partial_expired", "consolidated")

EDGES_SCHEMA = """
CREATE TABLE IF NOT EXISTS legal_edges (
    old_id TEXT NOT NULL,
    new_id TEXT NOT NULL,
    kind   TEXT NOT NULL,
    PRIMARY KEY (old_id, new_id, kind)
);
CREATE INDEX IF NOT EXISTS idx_legal_edges_new ON legal_edges(new_id);
"""


def normalize_edges(rows: Iterable[tuple[str, str, str]]) -> Iterator[tuple[str, str, str]]:
    """(doc_id, other_doc_id, relationship) → (old_id, new_id, kind); bỏ loại không dùng."""
    for doc_id, other, rel in rows:
        spec = EDGE_MAP.get((rel or "").strip())
        if spec is None:
            continue
        a, b = str(doc_id or "").strip(), str(other or "").strip()
        if not a or not b or a == b:
            continue
        side, kind = spec
        yield (b, a, kind) if side == "new" else (a, b, kind)


def write_edges(conn: sqlite3.Connection, rows: Iterable[tuple[str, str, str]]) -> dict:
    """Ghi (thay thế toàn bộ) bảng legal_edges; trả về thống kê theo loại cạnh."""
    conn.execute("DROP TABLE IF EXISTS legal_edges")
    conn.executescript(EDGES_SCHEMA)
    edges = set(normalize_edges(rows))
    conn.executemany("INSERT OR IGNORE INTO legal_edges VALUES (?, ?, ?)", sorted(edges))
    stats = {f"edges_{k}": 0 for k in EDGE_KINDS}
    for _, _, k in edges:
        stats[f"edges_{k}"] += 1
    stats["edges_total"] = len(edges)
    return stats


# ── Tra cứu văn bản thay thế ──────────────────────────────────
@dataclass(frozen=True)
class Successor:
    doc_id: str
    so_hieu: str
    loai: str
    title: str
    kind: str          # replaced | expired_by
    hops: int          # số bước đi theo chuỗi thay thế (luật 2005 → 2010 → 2020 là 2)


# Ưu tiên khi một văn bản có nhiều văn bản mới: "thay thế" nói rõ nội dung được kế
# thừa; "quy định hết hiệu lực" có thể chỉ là bãi bỏ (không có nội dung thay).
_KIND_RANK = {"replaced": 0, "expired_by": 1}
_USABLE = ("in_force", "partial")
MAX_HOPS = 3


def find_successor(index, doc_id: str, loai: str = "") -> tuple[Optional[Successor], bool]:
    """Văn bản thay thế tốt nhất theo thứ hạng (xem find_successors)."""
    succs, repealed = find_successors(index, doc_id, loai, limit=1)
    return (succs[0] if succs else None), repealed


def find_successors(index, doc_id: str, loai: str = "", limit: int = 3
                    ) -> tuple[list[Successor], bool]:
    """
    Các văn bản còn hiệu lực đã thay thế `doc_id` (đi theo chuỗi tối đa MAX_HOPS bước),
    xếp hạng, tối đa `limit`. Một luật có thể bị TÁCH thành nhiều luật (5,6% văn bản hết
    hiệu lực có ≥2 văn bản thay thế dùng được) — khi đó repair dò Điều trong từng văn bản
    và chọn theo nội dung, không theo thứ hạng.

    Trả về (successors, repealed_only):
    - successors: văn bản còn hiệu lực, có trong KB và chia theo Điều (để còn dò được
      Điều tương ứng). Ưu tiên: cạnh "thay thế" > cùng nhóm loại văn bản > mới hơn.
    - repealed_only: True khi không có văn bản thay thế nhưng có cạnh "bãi bỏ" — tức là
      quy định đã bị bãi bỏ chứ không được thay bằng quy định khác.
    """
    from src.verification.normalize import NON_ORIGINAL_LOAI
    from src.verification.verifier import _LOAI_FAMILY, _parse_date, effect_of

    fam = _LOAI_FAMILY.get(loai, loai)
    frontier, seen = [doc_id], {doc_id}
    for hop in range(1, MAX_HOPS + 1):
        cands, nxt = [], []
        best_kind: dict[str, str] = {}               # một cặp có thể có cả 2 loại cạnh → giữ loại mạnh
        for cur in frontier:
            for new_id, kind in index.edges_from(cur, ("replaced", "expired_by")):
                if new_id in seen:
                    continue
                if _KIND_RANK[kind] < _KIND_RANK.get(best_kind.get(new_id, ""), 9):
                    best_kind[new_id] = kind
        for new_id, kind in best_kind.items():
            seen.add(new_id)
            d = index.get_doc(new_id)
            if d is None or d.loai in NON_ORIGINAL_LOAI:
                continue
            if effect_of(d.tinh_trang) in _USABLE and d.in_kb and d.n_articles > 0:
                cands.append((d, kind))
            elif effect_of(d.tinh_trang) == "expired":
                nxt.append(new_id)              # văn bản mới cũng đã hết hiệu lực → đi tiếp
        if cands:
            def key(x):
                d, kind = x
                return (_KIND_RANK.get(kind, 9),
                        _LOAI_FAMILY.get(d.loai, d.loai) != fam,
                        -_parse_date(d.ngay_hieu_luc).toordinal())
            cands.sort(key=key)
            return [Successor(d.doc_id, d.so_hieu, d.loai, d.title, kind, hop)
                    for d, kind in cands[:limit]], False
        if not nxt:
            break
        frontier = nxt
    return [], bool(index.edges_from(doc_id, ("repealed",)))


# ── Dò Điều tương ứng trong văn bản thay thế ──────────────────
# Đồ thị chỉ ở mức VĂN BẢN: Điều 122 BLDS 2005 tương ứng Điều 117 BLDS 2015, nên không
# thể giữ nguyên số Điều. Hai tầng: lọc thô bằng bigram âm tiết (idf trong phạm vi văn
# bản) lấy top-k, rồi cross-encoder (cùng model với verifier) chọn Điều khớp nhận định.
_SYL_RE = re.compile(r"\w+")
_BIGRAM_CACHE: "OrderedDict[str, tuple[list[tuple[str, str, set]], dict]]" = OrderedDict()
_BIGRAM_LOCK = threading.Lock()
_BIGRAM_CACHE_MAX = 8                       # văn bản lớn nhất ~700 Điều → vài MB mỗi văn bản


def _bigrams(text: str) -> set:
    from src.verification.normalize import normalize_text
    s = _SYL_RE.findall(normalize_text(text))
    return {(a, b) for a, b in zip(s, s[1:])}


def _doc_articles(index, doc_id: str):
    with _BIGRAM_LOCK:
        hit = _BIGRAM_CACHE.get(doc_id)
        if hit is not None:
            _BIGRAM_CACHE.move_to_end(doc_id)
            return hit
    from src.verification.verifier import _HEADING_RE
    rows = index._conn().execute(
        "SELECT dieu, content FROM articles WHERE doc_id = ?", (doc_id,)).fetchall()
    arts = [(d, c or "", _bigrams(_HEADING_RE.sub("", c or "", count=1))) for d, c in rows]
    df: dict = {}
    for _, _, bg in arts:
        for g in bg:
            df[g] = df.get(g, 0) + 1
    n = max(len(arts), 1)
    idf = {g: math.log((n + 1) / (k + 0.5)) for g, k in df.items()}
    with _BIGRAM_LOCK:
        _BIGRAM_CACHE[doc_id] = (arts, idf)
        while len(_BIGRAM_CACHE) > _BIGRAM_CACHE_MAX:
            _BIGRAM_CACHE.popitem(last=False)
    return arts, idf


@dataclass(frozen=True)
class LocatedArticle:
    dieu: str
    content: str
    score: Optional[float]      # điểm cross-encoder 0..1; None khi không có scorer
    method: str                 # "ce" | "lexical"


def locate_article(index, scorer, doc_id: str, claim: str, dieu_hint: Optional[str] = None,
                   k: int = 30, min_score: Optional[float] = None) -> Optional[LocatedArticle]:
    """
    Điều của `doc_id` khớp nhất với nhận định `claim`.

    - dieu_hint: số Điều trong trích dẫn cũ, luôn được đưa vào ứng viên (văn bản thay thế
      đôi khi giữ nguyên bố cục) nhưng KHÔNG được ưu tiên.
    - min_score: có scorer mà điểm tốt nhất dưới ngưỡng → None (chỉ gợi ý văn bản,
      không gợi ý Điều — gợi ý Điều sai còn tệ hơn không gợi ý).
    """
    from src.verification.verifier import article_segments

    if not claim or not claim.strip():
        return None
    arts, idf = _doc_articles(index, doc_id)
    if not arts:
        return None
    q = _bigrams(claim)
    ranked = sorted(arts, key=lambda a: -sum(idf.get(g, 0.0) for g in q & a[2]))
    cands = ranked[:k]
    if dieu_hint is not None and all(a[0] != str(dieu_hint) for a in cands):
        cands += [a for a in arts if a[0] == str(dieu_hint)]
    if scorer is None:
        d, c, _ = cands[0]
        return LocatedArticle(d, c, None, "lexical")

    pairs, owner = [], []
    for i, (_, c, _) in enumerate(cands):
        for seg in article_segments(c):
            pairs.append((claim, seg))
            owner.append(i)
    scores = scorer(pairs)
    best: dict[int, float] = {}
    for i, s in zip(owner, scores):
        best[i] = max(best.get(i, 0.0), float(s))
    i = max(best, key=best.get)
    if min_score is not None and best[i] < min_score:
        return None
    d, c, _ = cands[i]
    return LocatedArticle(d, c, round(best[i], 4), "ce")
