"""
C4 — Sửa câu trả lời một lần khi verifier phát hiện trích dẫn KHÔNG HỢP LỆ.

Chỉ kích hoạt với trạng thái "invalid" (Điều không tồn tại, hết hiệu lực, nội dung
không khớp). "unverifiable" không kích hoạt: văn bản ngoài corpus chưa chắc là sai.

Đồ thị hiệu lực (use_graph=True): trích dẫn tới văn bản đã hết hiệu lực mà đồ thị biết
văn bản thay thế → dò Điều tương ứng trong văn bản đó (cross-encoder), ĐƯA Điều ấy vào
[CONTEXT] của lượt sửa và ghi gợi ý vào feedback. Không có đồ thị, model chỉ biết "hết
hiệu lực" và thường bỏ luôn nhận định vì luật mới không nằm trong [CONTEXT].

Không sửa generator.py: dựng messages riêng, KHÔNG kèm conversation history của
generator (history là dùng chung giữa các request — đưa vào sẽ lẫn ngữ cảnh), và
gọi thẳng client mà generator đã khởi tạo.
"""

from dataclasses import dataclass
from typing import Any, Optional, Sequence

from loguru import logger

from src.retrieval import generator as _gen
from src.retrieval.generator import SYSTEM_PROMPT, find_loop_cut
from src.verification.verifier import REASON_TEXT, CitationResult, VerificationReport

# generator.py (03/12) tách CONTEXT_TEMPLATE thành _VI/_EN; import cứng tên cũ làm repair
# lỗi ImportError → Stage 6 trả None cho MỌI câu có trích dẫn sai. Đọc mềm để không gãy lại.
CONTEXT_TEMPLATE = getattr(_gen, "CONTEXT_TEMPLATE", None) or _gen.CONTEXT_TEMPLATE_VI


def _user_prompt(generator: Any, query: str, chunks: list) -> str:
    """Dùng đúng cách generator dựng prompt (giữ ngôn ngữ câu hỏi); lùi về template VI."""
    build = getattr(generator, "_build_user_prompt", None)
    if callable(build):
        try:
            return build(query, chunks)
        except Exception:
            pass
    return CONTEXT_TEMPLATE.format(chunks=generator._build_context(chunks), query=query)

FEEDBACK_TEMPLATE = """Hệ thống kiểm chứng phát hiện các trích dẫn sau trong câu trả lời trên KHÔNG hợp lệ:
{problems}

Các Điều có trong [CONTEXT] (chỉ được trích dẫn các Điều này):
{sources}

Hãy viết lại TOÀN BỘ câu trả lời:
- Sửa hoặc bỏ các trích dẫn không hợp lệ ở trên; ghi đúng số Điều và số hiệu văn bản như trong [CONTEXT].
- Nhận định nào không có căn cứ trong [CONTEXT] thì bỏ, không thay bằng điều luật khác ngoài [CONTEXT].
- Giữ cách trình bày như câu trả lời trước. Không nhắc tới việc kiểm chứng."""


@dataclass
class RepairOutcome:
    attempted: bool = False
    accepted: bool = False
    invalid_before: int = 0
    invalid_after: Optional[int] = None
    note: Optional[str] = None


def _label(r: CitationResult) -> str:
    doc = " ".join(x for x in (r.loai, r.so_hieu) if x) or "không rõ văn bản"
    return f'"{r.text}" ({doc})'


def _key(r: CitationResult) -> tuple:
    return (r.doc_id, r.dieu, r.khoan)


def graph_hints(verifier: Any, report: VerificationReport,
                use_dieu_hint: bool = True) -> tuple[dict, list[dict]]:
    """
    (gợi ý theo trích dẫn, các Điều thay thế cần thêm vào context).
    Chỉ xét trích dẫn invalid có `superseded_by` (verifier phải bật use_graph).
    use_dieu_hint=False chỉ dùng khi đánh giá: không đưa số Điều cũ vào ứng viên.
    """
    from src.verification.legal_graph import locate_article

    hints, extra, added, located = {}, [], set(), {}
    for r in report.citations:
        sup = r.superseded_by
        if r.status != "invalid" or not sup or _key(r) in hints:
            continue
        if sup.get("repealed_only"):
            hints[_key(r)] = "văn bản này đã bị bãi bỏ, không có văn bản thay thế"
            continue
        # Luật bị tách thành nhiều luật → dò trong từng văn bản, chọn văn bản có Điều khớp nhất
        best_sup, la = None, None
        for cand in [sup] + list(sup.get("alternatives") or []):
            lk = (cand["doc_id"], r.claim)
            if lk not in located:
                located[lk] = locate_article(verifier.index, getattr(verifier, "scorer", None),
                                             cand["doc_id"], r.claim,
                                             dieu_hint=r.dieu if use_dieu_hint else None,
                                             min_score=verifier.th.ce_low)
            hit = located[lk]
            if hit is not None and (la is None or (hit.score or 0) > (la.score or 0)):
                best_sup, la = cand, hit
        if la is None:
            # Không Điều nào của văn bản thay thế hỗ trợ nhận định (vd dataset thiếu cạnh tới
            # luật mới thực sự chứa quy định) → KHÔNG đẩy model sang trích văn bản đó.
            names = ", ".join(f"{c.get('loai', '')} số {c['so_hieu']}".strip()
                              for c in [sup] + list(sup.get("alternatives") or []))
            hints[_key(r)] = (f"văn bản này đã hết hiệu lực (văn bản thay thế: {names}, nhưng không "
                              f"có Điều nào của văn bản đó hỗ trợ nhận định này — không trích văn bản "
                              f"đó cho nhận định này)")
            continue
        sup = best_sup
        doc_name = f"{sup.get('loai', '')} số {sup['so_hieu']}".strip()
        hints[_key(r)] = (f"văn bản này đã được thay thế bởi {doc_name}; "
                          f"quy định tương ứng là Điều {la.dieu} {doc_name} (đã có trong [CONTEXT])")
        if (sup["doc_id"], la.dieu) not in added:
            added.add((sup["doc_id"], la.dieu))
            extra.append({"chunk_id": f"{sup['doc_id']}_dieu_{la.dieu}", "doc_id": sup["doc_id"],
                          "dieu": la.dieu, "content": la.content,
                          "metadata": {"so_hieu": sup["so_hieu"], "loai_van_ban": sup.get("loai", ""),
                                       "title": sup.get("title", "")},
                          "graph_successor": True, "ce_score": la.score})
    return hints, extra


def build_feedback(report: VerificationReport, chunks: Sequence[dict],
                   hints: Optional[dict] = None) -> str:
    seen, problems = set(), []
    for r in report.citations:
        if r.status != "invalid":
            continue
        key = (r.doc_id, r.dieu, r.khoan)
        if key in seen:
            continue
        seen.add(key)
        why = "; ".join(REASON_TEXT.get(x, x) for x in r.reasons
                        if x in ("dieu_out_of_range", "khoan_not_found", "expired",
                                 "content_mismatch", "quote_mismatch"))
        hint = (hints or {}).get(key)
        problems.append(f"- {_label(r)}: {why or 'không hợp lệ'}" + (f" — {hint}" if hint else ""))
    sources = []
    for i, ch in enumerate(chunks, start=1):
        meta = ch.get("metadata") if isinstance(ch.get("metadata"), dict) else {}
        so = meta.get("so_hieu") or ch.get("doc_id", "")
        loai = meta.get("loai_van_ban", "")
        if ch.get("dieu"):
            sources.append(f"- [{i}] {loai} {so} — Điều {ch['dieu']}".replace("  ", " "))
    return FEEDBACK_TEMPLATE.format(problems="\n".join(problems),
                                    sources="\n".join(sources) or "(không có)")


def _resolve_provider_model(generator: Any, llm_provider: Optional[str],
                            llm_model: Optional[str]) -> tuple[str, Optional[str]]:
    if hasattr(generator, "_resolve_backend"):
        return generator._resolve_backend(llm_provider, llm_model)
    provider = (llm_provider or getattr(generator, "_backend", "lmstudio")).strip().lower()
    return provider, llm_model or getattr(generator, "model", None)


def _call_llm(generator: Any, query: str, chunks: Sequence[dict], answer: str,
              feedback: str, llm_provider: Optional[str] = None,
              llm_model: Optional[str] = None) -> Optional[str]:
    from src.retrieval.generator import MAX_CONTEXT_CHUNKS
    chunks = list(chunks)[:MAX_CONTEXT_CHUNKS]
    user_content = _user_prompt(generator, query, chunks)

    provider, target_model = _resolve_provider_model(generator, llm_provider, llm_model)
    if provider == "gemini":
        prompt = f"{user_content}\n\n[CÂU TRẢ LỜI TRƯỚC]\n{answer}\n\n[YÊU CẦU SỬA]\n{feedback}"
        resp = generator._gemini_client.models.generate_content(
            model=target_model or generator._gemini_model_name,
            contents=prompt,
            config=generator._gemini_config,
        )
        text = (resp.text or "").strip() if resp else ""
    elif provider == "ollama":
        import ollama as ollama_sdk
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
            {"role": "assistant", "content": answer},
            {"role": "user", "content": feedback},
        ]
        model = (target_model or getattr(generator, "_ollama_model", None) or "qwen3:4b").strip()
        options = {
            "temperature": max(getattr(generator, "temperature", 0.25), 0.25),
            "top_p": 0.9,
            "repeat_penalty": 1.1,
            "num_predict": getattr(generator, "max_tokens", 2048),
            "num_ctx": getattr(generator, "_ollama_num_ctx", 32768),
        }
        client = ollama_sdk.Client(host=generator._ollama_host)
        try:
            resp = client.chat(model=model, messages=messages, stream=False, think=False, options=options)
        except TypeError:
            resp = client.chat(model=model, messages=messages, stream=False, options=options)
        msg = resp.get("message") if isinstance(resp, dict) else getattr(resp, "message", None)
        content = msg.get("content") if isinstance(msg, dict) else getattr(msg, "content", None)
        text = (content or "").strip()
    else:
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
            {"role": "assistant", "content": answer},
            {"role": "user", "content": feedback},
        ]
        resp = generator.client.chat.completions.create(
            model=target_model or generator.model, messages=messages,
            temperature=generator.temperature, max_tokens=generator.max_tokens)
        text = (resp.choices[0].message.content or "").strip() if resp.choices else ""
    if text:
        cut = find_loop_cut(text)
        text = text[:cut].strip() if cut is not None else text
    return text or None


def repair_answer(verifier: Any, generator: Any, query: str, answer: str,
                  chunks: Sequence[dict], report: VerificationReport,
                  use_graph: bool = False,
                  llm_provider: Optional[str] = None,
                  llm_model: Optional[str] = None,
                  ) -> tuple[str, VerificationReport, RepairOutcome]:
    """
    Trả về (câu trả lời cuối, báo cáo của câu trả lời cuối, kết quả sửa).
    Chỉ nhận bản sửa khi số trích dẫn không hợp lệ GIẢM và bản sửa không phải là bỏ
    sạch trích dẫn (bỏ hết trích dẫn thì 0 lỗi nhưng mất căn cứ — không phải sửa).
    """
    out = RepairOutcome(invalid_before=report.n_invalid)
    if report.n_invalid == 0:
        return answer, report, out
    out.attempted = True
    hints: dict = {}
    if use_graph:
        try:
            hints, extra = graph_hints(verifier, report)
        except Exception as e:                      # đồ thị lỗi → sửa như cũ
            logger.warning(f"Stage 6 repair: gợi ý từ đồ thị lỗi, bỏ qua: {e}")
            hints, extra = {}, []
        if extra:
            # Điều thay thế đứng ĐẦU để không bị _call_llm cắt mất (MAX_CONTEXT_CHUNKS);
            # feedback, prompt và bước kiểm lại dùng CÙNG danh sách nên số [i] khớp nhau.
            have = {(str(c.get("doc_id")), str(c.get("dieu"))) for c in chunks}
            extra = [c for c in extra if (c["doc_id"], c["dieu"]) not in have]
            chunks = extra + list(chunks)
            logger.info(f"Stage 6 repair: đồ thị thêm {len(extra)} Điều thay thế vào context")
    try:
        new = _call_llm(
            generator, query, chunks, answer, build_feedback(report, chunks, hints),
            llm_provider=llm_provider, llm_model=llm_model,
        )
    except Exception as e:
        out.note = f"llm_error: {type(e).__name__}"
        logger.warning(f"Stage 6 repair: gọi LLM lỗi: {e}")
        return answer, report, out
    if not new:
        out.note = "empty_response"
        return answer, report, out

    new_report = verifier.verify(new, chunks)
    out.invalid_after = new_report.n_invalid
    # Bản sửa phải còn ít nhất một trích dẫn không sai. Nếu không, giữ bản gốc kèm cờ
    # lỗi cho người dùng thấy — câu trả lời không căn cứ không phải là "đã sửa".
    new_ok = new_report.counts["valid"] + new_report.counts["warning"]
    if new_report.n_invalid < report.n_invalid and new_ok >= 1:
        out.accepted = True
        return new, new_report, out
    out.note = "not_better"
    return answer, report, out
