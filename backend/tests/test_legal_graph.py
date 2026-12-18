"""
Unit test cho đồ thị hiệu lực (legal_graph.py): chiều cạnh, chọn văn bản thay thế.

Chỉ mục SQLite tí hon trong tmp_path, dựng từ đúng SCHEMA thật. Ca BLDS 2005 → 2015
lấy từ dữ liệu thật: cặp này có CẢ cạnh "Thay thế" lẫn "Văn bản quy định hết hiệu lực".

Chạy từ backend/:  pytest tests/test_legal_graph.py
"""

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from src.verification.citation_index import SCHEMA, CitationIndex
from src.verification.legal_graph import find_successor, normalize_edges, write_edges

DOCS = [
    # doc_id, so_hieu, loai, title, tinh_trang, in_kb, n_articles, ngay_hieu_luc
    ("95942", "91/2015/QH13", "Bộ luật", "Bộ luật Dân sự 2015", "Còn hiệu lực", 1, 689, "01/01/2017"),
    ("18128", "33/2005/QH11", "Bộ luật", "Bộ luật Dân sự 2005", "Hết hiệu lực toàn bộ", 0, 0, "01/01/2006"),
    ("vb_dich", "33/2005/QH11", "Bản dịch văn bản", "Code 33/2005", "Còn hiệu lực", 1, 5, "01/01/2006"),
    # chuỗi 2 bước: A (2008) → B (2012, đã hết hiệu lực) → C (2016, còn hiệu lực)
    ("A", "1/2008/NĐ-CP", "Nghị định", "Nghị định A", "Hết hiệu lực toàn bộ", 0, 0, "01/01/2008"),
    ("B", "2/2012/NĐ-CP", "Nghị định", "Nghị định B", "Hết hiệu lực toàn bộ", 0, 0, "01/01/2012"),
    ("C", "3/2016/NĐ-CP", "Nghị định", "Nghị định C", "Còn hiệu lực", 1, 10, "01/01/2016"),
    # chỉ bị bãi bỏ, không có văn bản thay
    ("R", "9/2010/TT-BTC", "Thông tư", "Thông tư R", "Hết hiệu lực toàn bộ", 0, 0, "01/01/2010"),
    ("Q", "8/2015/TT-BTC", "Thông tư", "Thông tư Q", "Còn hiệu lực", 1, 3, "01/01/2015"),
    # văn bản mới còn hiệu lực nhưng không có trong KB → không dùng được để dò Điều
    ("X", "5/2009/QĐ-TTg", "Quyết định", "Quyết định X", "Hết hiệu lực toàn bộ", 0, 0, "01/01/2009"),
    ("Y", "6/2019/QĐ-TTg", "Quyết định", "Quyết định Y", "Còn hiệu lực", 0, 0, "01/01/2019"),
]

RELATIONSHIPS = [
    # (doc_id, other_doc_id, relationship) đúng như dataset HF
    ("95942", "18128", "Thay thế"),                          # doc_id là văn bản MỚI
    ("18128", "95942", "Văn bản quy định hết hiệu lực"),     # doc_id là văn bản CŨ
    ("95942", "18128", "Dẫn chiếu"),                         # không dùng
    ("vb_dich", "18128", "Thay thế"),                        # bản dịch → bỏ
    ("A", "B", "Văn bản quy định hết hiệu lực"),
    ("C", "B", "Thay thế"),
    ("Q", "R", "Bãi bỏ"),
    ("Y", "X", "Thay thế"),
]


@pytest.fixture(scope="module")
def index(tmp_path_factory) -> CitationIndex:
    path = tmp_path_factory.mktemp("lg") / "citation_index.sqlite"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    for d, so, loai, title, tt, kb, n, hl in DOCS:
        conn.execute("INSERT INTO documents (doc_id, so_hieu, so_hieu_norm, loai, title, tinh_trang, "
                     "in_kb, n_articles, ngay_hieu_luc) VALUES (?,?,?,?,?,?,?,?,?)",
                     (d, so, so, loai, title, tt, kb, n, hl))
    write_edges(conn, RELATIONSHIPS)
    conn.commit()
    conn.close()
    return CitationIndex(path)


class TestNormalize:
    def test_direction_new_side(self):
        assert list(normalize_edges([("new", "old", "Thay thế")])) == [("old", "new", "replaced")]

    def test_direction_old_side(self):
        assert list(normalize_edges([("old", "new", "Văn bản quy định hết hiệu lực")])) == \
            [("old", "new", "expired_by")]

    def test_unused_and_self_loops_dropped(self):
        rows = [("a", "b", "Căn cứ"), ("a", "b", "Dẫn chiếu"), ("a", "a", "Thay thế"), ("", "b", "Thay thế")]
        assert list(normalize_edges(rows)) == []

    def test_stats(self, tmp_path):
        conn = sqlite3.connect(tmp_path / "x.sqlite")
        st = write_edges(conn, RELATIONSHIPS)
        assert st["edges_total"] == 7 and st["edges_replaced"] == 4 and st["edges_repealed"] == 1


class TestSuccessor:
    def test_blds_2005_to_2015_prefers_replaced(self, index):
        s, rep = find_successor(index, "18128", "Bộ luật")
        assert s.doc_id == "95942" and s.kind == "replaced" and s.hops == 1 and not rep

    def test_translation_never_successor(self, index):
        s, _ = find_successor(index, "18128", "Bộ luật")
        assert s.doc_id != "vb_dich"

    def test_chain_two_hops(self, index):
        s, _ = find_successor(index, "A", "Nghị định")
        assert s.doc_id == "C" and s.hops == 2

    def test_repealed_only(self, index):
        assert find_successor(index, "R", "Thông tư") == (None, True)

    def test_successor_outside_kb_unusable(self, index):
        assert find_successor(index, "X", "Quyết định") == (None, False)

    def test_in_force_doc_has_no_successor(self, index):
        assert find_successor(index, "95942", "Bộ luật") == (None, False)


def test_old_index_without_edges_table(tmp_path):
    """Chỉ mục dựng trước khi có legal_edges: tra cứu trả rỗng, không lỗi."""
    path = tmp_path / "old.sqlite"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.close()
    ix = CitationIndex(path)
    assert ix.edges_from("18128", ("replaced",)) == []
    assert find_successor(ix, "18128", "Bộ luật") == (None, False)


# ── Bước 3: verifier gắn superseded_by + graph-guided repair ──────────
from src.verification.legal_graph import locate_article
from src.verification.repair import build_feedback, graph_hints, repair_answer
from src.verification.verifier import CitationVerifier

BLDS15_117 = ("Điều 117. Điều kiện có hiệu lực của giao dịch dân sự\n\n"
              "1. Giao dịch dân sự có hiệu lực khi có đủ các điều kiện sau đây:\n\n"
              "a) Chủ thể có năng lực pháp luật dân sự, năng lực hành vi dân sự phù hợp;\n\n"
              "b) Chủ thể tham gia giao dịch dân sự hoàn toàn tự nguyện.")
BLDS15_385 = ("Điều 385. Khái niệm hợp đồng\n\n"
              "Hợp đồng là sự thỏa thuận giữa các bên về việc xác lập, thay đổi hoặc chấm dứt "
              "quyền, nghĩa vụ dân sự.")
BLDS15_122 = ("Điều 122. Giao dịch dân sự vô hiệu\n\n"
              "Giao dịch dân sự không có một trong các điều kiện được quy định tại Điều 117 thì vô hiệu.")
CLAIM_ANSWER = ("Theo Điều 122 Bộ luật Dân sự số 33/2005/QH11, giao dịch dân sự có hiệu lực khi chủ thể "
                "có năng lực hành vi dân sự và tham gia giao dịch hoàn toàn tự nguyện.")
FIXED_ANSWER = ("Theo Điều 117 Bộ luật Dân sự số 91/2015/QH13, giao dịch dân sự có hiệu lực khi chủ thể "
                "có năng lực hành vi dân sự và tham gia giao dịch hoàn toàn tự nguyện.")


# Luật bị TÁCH (như Luật GTĐB 2008 → Luật Đường bộ + Luật TTATGT 2024): G1 xếp hạng cao hơn
# (hiệu lực sau) nhưng quy định về biển số nằm ở G2 → phải chọn theo nội dung.
SPLIT_DOCS = [
    ("G", "23/2008/QH12", "Luật", "Luật Giao thông 2008", "Hết hiệu lực toàn bộ", 0, 0, "01/07/2009"),
    ("G1", "35/2024/QH15", "Luật", "Luật Đường bộ 2024", "Còn hiệu lực", 1, 1, "01/02/2025"),
    ("G2", "36/2024/QH15", "Luật", "Luật Trật tự giao thông 2024", "Còn hiệu lực", 1, 1, "01/01/2025"),
]
SPLIT_RELS = [("G1", "G", "Thay thế"), ("G2", "G", "Thay thế")]
ROAD_5 = "Điều 5. Quy hoạch mạng lưới đường bộ\n\nQuy hoạch mạng lưới đường bộ là quy hoạch ngành quốc gia."
TRAFFIC_39 = ("Điều 39. Đăng ký xe\n\nXe máy phải đăng ký và gắn biển số do cơ quan nhà nước "
              "có thẩm quyền cấp trước khi tham gia giao thông.")
SPLIT_ANSWER = ("Theo Điều 49 Luật Giao thông số 23/2008/QH12, xe máy phải đăng ký và gắn biển số do cơ quan "
                "nhà nước có thẩm quyền cấp.")


def fake_scorer(pairs):
    """Cross-encoder giả: điểm = tỉ lệ từ của nhận định có trong đoạn Điều."""
    out = []
    for claim, seg in pairs:
        c, s = set(claim.lower().split()), set(seg.lower().split())
        out.append(len(c & s) / max(len(c), 1))
    return out


@pytest.fixture(scope="module")
def gindex(tmp_path_factory) -> CitationIndex:
    path = tmp_path_factory.mktemp("lg3") / "citation_index.sqlite"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    for d, so, loai, title, tt, kb, n, hl in DOCS:
        n = 3 if d == "95942" else n
        conn.execute("INSERT INTO documents (doc_id, so_hieu, so_hieu_norm, loai, title, tinh_trang, "
                     "in_kb, n_articles, ngay_hieu_luc) VALUES (?,?,?,?,?,?,?,?,?)",
                     (d, so, so, loai, title, tt, kb, n, hl))
    for d, so, loai, title, tt, kb, n, hl in SPLIT_DOCS:
        conn.execute("INSERT INTO documents (doc_id, so_hieu, so_hieu_norm, loai, title, tinh_trang, "
                     "in_kb, n_articles, ngay_hieu_luc) VALUES (?,?,?,?,?,?,?,?,?)",
                     (d, so, so, loai, title, tt, kb, n, hl))
    conn.executemany("INSERT INTO articles VALUES (?,?,?)",
                     [("95942", "117", BLDS15_117), ("95942", "385", BLDS15_385),
                      ("95942", "122", BLDS15_122), ("G1", "5", ROAD_5), ("G2", "39", TRAFFIC_39)])
    write_edges(conn, RELATIONSHIPS + SPLIT_RELS)
    conn.commit()
    conn.close()
    return CitationIndex(path)


class _Msg:
    def __init__(self, content):
        self.message = type("M", (), {"content": content})()


class FakeGenerator:
    _backend = "lmstudio"
    model, temperature, max_tokens = "fake", 0.1, 512

    def __init__(self, reply):
        self.reply, self.calls = reply, []
        gen = self

        class _Completions:
            def create(self, **kw):
                gen.calls.append(kw)
                return type("R", (), {"choices": [_Msg(gen.reply)]})()
        self.client = type("C", (), {"chat": type("Ch", (), {"completions": _Completions()})()})()

    def _build_context(self, chunks):
        return "\n".join(f"[{i}] {c.get('doc_id')} — {c.get('dieu')}" for i, c in enumerate(chunks, 1))


class TestGraphVerifier:
    def test_off_by_default_and_status_unchanged(self, gindex):
        off = CitationVerifier(gindex, scorer=fake_scorer).verify(CLAIM_ANSWER).citations[0]
        on = CitationVerifier(gindex, scorer=fake_scorer, use_graph=True).verify(CLAIM_ANSWER).citations[0]
        assert off.superseded_by is None
        assert on.superseded_by["doc_id"] == "95942" and on.superseded_by["kind"] == "replaced"
        assert off.status == on.status == "invalid" and off.reasons == on.reasons

    def test_in_force_citation_not_annotated(self, gindex):
        r = CitationVerifier(gindex, scorer=fake_scorer, use_graph=True).verify(FIXED_ANSWER).citations[0]
        assert r.superseded_by is None and r.status == "valid"


class TestLocate:
    CLAIM = "giao dịch dân sự có hiệu lực khi chủ thể có năng lực hành vi dân sự và hoàn toàn tự nguyện"

    def test_finds_renumbered_article_not_same_number(self, gindex):
        # trích dẫn cũ là Điều 122; Điều 122 của BLDS 2015 tồn tại nhưng nói chuyện khác
        la = locate_article(gindex, fake_scorer, "95942", self.CLAIM, dieu_hint="122")
        assert la.dieu == "117" and la.method == "ce"

    def test_lexical_without_scorer(self, gindex):
        assert locate_article(gindex, None, "95942", self.CLAIM).dieu == "117"

    def test_below_threshold_gives_none(self, gindex):
        assert locate_article(gindex, fake_scorer, "95942", "thuế thu nhập doanh nghiệp", min_score=0.5) is None

    def test_empty_claim(self, gindex):
        assert locate_article(gindex, fake_scorer, "95942", "  ") is None


class TestGraphRepair:
    def _report(self, gindex, use_graph):
        v = CitationVerifier(gindex, scorer=fake_scorer, use_graph=use_graph)
        v.th.ce_low = v.th.ce_high = 0.5
        return v, v.verify(CLAIM_ANSWER)

    def test_hints_and_successor_chunk(self, gindex):
        v, rep = self._report(gindex, True)
        hints, extra = graph_hints(v, rep)
        (hint,) = hints.values()
        assert "91/2015/QH13" in hint and "Điều 117" in hint
        assert [(c["doc_id"], c["dieu"]) for c in extra] == [("95942", "117")]
        assert "Điều 117" in build_feedback(rep, extra, hints)

    def test_repair_with_graph_injects_article_first(self, gindex):
        v, rep = self._report(gindex, True)
        gen = FakeGenerator(FIXED_ANSWER)
        final, new_rep, out = repair_answer(v, gen, "q", CLAIM_ANSWER, [], rep, use_graph=True)
        msgs = gen.calls[0]["messages"]
        assert "[1] 95942 — 117" in msgs[1]["content"]          # Điều thay thế đứng đầu context
        assert "91/2015/QH13" in msgs[-1]["content"]
        assert out.accepted and final == FIXED_ANSWER and new_rep.n_invalid == 0

    def test_repair_without_graph_unchanged(self, gindex):
        v, rep = self._report(gindex, False)
        gen = FakeGenerator(FIXED_ANSWER)
        repair_answer(v, gen, "q", CLAIM_ANSWER, [], rep)
        msgs = gen.calls[0]["messages"]
        assert "91/2015/QH13" not in msgs[-1]["content"] and "95942" not in msgs[1]["content"]

    def test_graph_error_falls_back(self, gindex, monkeypatch):
        import src.verification.repair as rp
        v, rep = self._report(gindex, True)
        monkeypatch.setattr(rp, "graph_hints", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
        gen = FakeGenerator(FIXED_ANSWER)
        _, _, out = rp.repair_answer(v, gen, "q", CLAIM_ANSWER, [], rep, use_graph=True)
        assert out.attempted and len(gen.calls) == 1


class TestSplitLaw:
    def _report(self, gindex, answer):
        v = CitationVerifier(gindex, scorer=fake_scorer, use_graph=True)
        v.th.ce_low = v.th.ce_high = 0.5
        return v, v.verify(answer)

    def test_alternatives_listed(self, gindex):
        _, rep = self._report(gindex, SPLIT_ANSWER)
        sup = rep.citations[0].superseded_by
        assert sup["doc_id"] == "G1" and [a["doc_id"] for a in sup["alternatives"]] == ["G2"]

    def test_chooses_successor_by_content(self, gindex):
        v, rep = self._report(gindex, SPLIT_ANSWER)
        hints, extra = graph_hints(v, rep)
        assert [(c["doc_id"], c["dieu"]) for c in extra] == [("G2", "39")]
        assert "36/2024/QH15" in next(iter(hints.values()))

    def test_no_supporting_article_hedged(self, gindex):
        ans = "Theo Điều 49 Luật Giao thông số 23/2008/QH12, thuế thu nhập doanh nghiệp được miễn hoàn toàn."
        v, rep = self._report(gindex, ans)
        hints, extra = graph_hints(v, rep)
        (h,) = hints.values()
        assert extra == [] and "không trích văn bản đó" in h
