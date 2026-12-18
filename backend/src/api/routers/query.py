import re
import threading
import time
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from loguru import logger

from src.api.schemas import QueryRequest, QueryResponse, RetrievedChunk
from src.retrieval.dense_retriever import DenseRetriever
from src.retrieval.sparse_retriever import SparseRetriever
from src.retrieval.graph_expander import GraphExpander
from src.retrieval.rrf_fusion import reciprocal_rank_fusion
from src.retrieval.reranker import CrossEncoderReranker
from src.retrieval.generator import LegalGenerator
from src.retrieval.query_rewriter import QueryRewriter
from src.retrieval.web_tools import (
    execute_slash_command,
    parse_slash_command,
    run_llm_tool_calling_round,
    serialize_tool_calls_for_response,
)
try:
    from src.verification.stage import get_verifier, run_citation_stage
except Exception as _e:  # Stage 6 là phần thêm: lỗi import không được làm sập router
    logger.warning(f"Stage 6 (Citation Verification) không import được, bỏ qua: {_e}")
    def get_verifier(_reranker=None):
        return None
    def run_citation_stage(**_kwargs):
        return None
from config.settings import (
    VECTOR_DB_TYPE, QDRANT_HOST, QDRANT_PORT, QDRANT_COLLECTION_NAME,
    QDRANT_URL, QDRANT_API_KEY,
    PINECONE_API_KEY, PINECONE_ENVIRONMENT, PINECONE_INDEX_NAME, EMBEDDING_MODEL,
    INDEXES_DIR, PROCESSED_DATA_DIR,
    NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD,
    LLM_BASE_URL, LLM_API_KEY, LLM_MODEL_NAME,
    OLLAMA_HOST, OLLAMA_MODEL_NAME, OLLAMA_NUM_CTX,
    ANSWER_TEMPERATURE, MAX_TOKENS,
    GEMINI_API_KEY, GEMINI_MODEL,
)

router = APIRouter()

# ─── Heuristic Specificity Classifier (thay thế PhoBERT RoutingClassifier) ───
# "narrow"  → query có số điều/luật/nghị định cụ thể → precision mode (top_k×2, depth=1)
# "broad"   → query chung, khái niệm rộng → recall mode (top_k×4, depth=2)
_NARROW_PATTERNS = re.compile(
    r"""
    (?:Điều\s*\d+)           # "Điều 15", "Điều 3a"
    | (?:Khoản\s*\d+)         # "Khoản 2"
    | (?:(?:Luật|Nghị\s*định|Thông\s*tư|Quyết\s*định|Nghị\s*quyết|Pháp\s*lệnh)
        \s+\d+[/-]\d+)          # "Luật 36/2009", "NQ 101/2023"
    | (?:\d{2,}/\d{4}/(?:QH|NĐ|TT|QĐ)\S*) # "48/2010/QH12", "01/2024/TT-BTC"
    """,
    re.VERBOSE | re.IGNORECASE
)

def _classify_specificity(query: str) -> str:
    """Phân loại độ đặc thù câu hỏi bằng heuristic regex (không cần LLM/ML)."""
    return "narrow" if _NARROW_PATTERNS.search(query) else "broad"

# Lazy-initialized singletons (tránh load model khi import), bảo vệ bằng _init_lock
_init_lock = threading.Lock()
_dense_retriever: DenseRetriever | None = None
_sparse_retriever: SparseRetriever | None = None
_graph_expander: GraphExpander | None = None
_reranker: CrossEncoderReranker | None = None
_generator: LegalGenerator | None = None
_query_rewriter: QueryRewriter | None = None
_chunks_cache: dict = {}


def _get_retrievers():
    global _dense_retriever, _sparse_retriever, _graph_expander
    global _reranker, _generator, _query_rewriter, _chunks_cache

    if _dense_retriever is not None:
        return _dense_retriever, _sparse_retriever, _graph_expander, _reranker, _generator, _query_rewriter, _chunks_cache

    with _init_lock:
        if _dense_retriever is None:
            t0 = time.time()
            logger.info("Initializing all RAG components in parallel...")
            chunks_path = PROCESSED_DATA_DIR / "chunks" / "chunks.jsonl"

            def _init_dense():
                return DenseRetriever(
                    db_type=VECTOR_DB_TYPE,
                    qdrant_host=QDRANT_HOST,
                    qdrant_port=QDRANT_PORT,
                    qdrant_url=QDRANT_URL,
                    qdrant_api_key=QDRANT_API_KEY,
                    qdrant_collection=QDRANT_COLLECTION_NAME,
                    pinecone_api_key=PINECONE_API_KEY,
                    pinecone_env=PINECONE_ENVIRONMENT,
                    pinecone_index=PINECONE_INDEX_NAME,
                    model_name=EMBEDDING_MODEL,
                )

            def _init_sparse():
                return SparseRetriever(index_dir=INDEXES_DIR / "bm25", chunks_path=chunks_path)

            def _init_graph():
                return GraphExpander(uri=NEO4J_URI, user=NEO4J_USER, password=NEO4J_PASSWORD)

            def _init_reranker():
                return CrossEncoderReranker(model_name="BAAI/bge-reranker-large")

            def _init_generator():
                return LegalGenerator(
                    base_url=LLM_BASE_URL,
                    api_key=LLM_API_KEY,
                    model=LLM_MODEL_NAME,
                    temperature=ANSWER_TEMPERATURE,
                    max_tokens=MAX_TOKENS,
                    gemini_api_key=GEMINI_API_KEY,
                    gemini_model=GEMINI_MODEL,
                    ollama_host=OLLAMA_HOST,
                    ollama_model=OLLAMA_MODEL_NAME,
                    ollama_num_ctx=OLLAMA_NUM_CTX,
                )

            def _init_rewriter():
                return QueryRewriter(
                    base_url=LLM_BASE_URL,
                    api_key=LLM_API_KEY,
                    model=LLM_MODEL_NAME,
                    ollama_host=OLLAMA_HOST,
                    ollama_model=OLLAMA_MODEL_NAME,
                    gemini_api_key=GEMINI_API_KEY,
                    gemini_model=GEMINI_MODEL,
                )

            with ThreadPoolExecutor(max_workers=6) as pool:
                f_dense = pool.submit(_init_dense)
                f_sparse = pool.submit(_init_sparse)
                f_graph = pool.submit(_init_graph)
                f_rerank = pool.submit(_init_reranker)
                f_gen = pool.submit(_init_generator)
                f_rewrite = pool.submit(_init_rewriter)

                sparse_r = f_sparse.result()
                graph_r = f_graph.result()
                rerank_r = f_rerank.result()
                gen_r = f_gen.result()
                rewrite_r = f_rewrite.result()
                dense_r = f_dense.result()

            # Tái sử dụng chunks_cache đã nạp bởi SparseRetriever thay vì đọc chunks.jsonl lần 2
            if getattr(sparse_r, "chunks_cache", None):
                _chunks_cache = sparse_r.chunks_cache
            elif chunks_path.exists():
                with open(chunks_path, "r", encoding="utf-8") as f:
                    for line in f:
                        data = json.loads(line)
                        _chunks_cache[data["chunk_id"]] = data

            _sparse_retriever = sparse_r
            _graph_expander = graph_r
            _reranker = rerank_r
            _generator = gen_r
            _query_rewriter = rewrite_r
            _dense_retriever = dense_r
            logger.info(f"All RAG components initialized in {time.time() - t0:.2f}s (chunks_cache={len(_chunks_cache)})")

    return _dense_retriever, _sparse_retriever, _graph_expander, _reranker, _generator, _query_rewriter, _chunks_cache


def prewarm_rag_pipeline():
    """Pre-warm toàn bộ RAG components + Stage 6 verifier ngay khi khởi động server."""
    try:
        t0 = time.time()
        from src.indexing.bm25_builder import tokenize_vietnamese
        tokenize_vietnamese("khởi tạo bộ tách từ")
        _get_retrievers()
        get_verifier(_reranker)
        logger.info(f"Pre-warm RAG + Stage 6 hoàn tất trong {time.time() - t0:.2f}s")
    except Exception as e:
        logger.warning(f"Pre-warm RAG gặp lỗi (sẽ lazy-init khi có request): {e}")


def _run_stage0_web_tools(request: QueryRequest, slash_cmd: str | None, effective_query: str, generator: LegalGenerator):
    """Thực thi Stage 0 (Slash Command / Web Function Calling) độc lập để chạy song song với RAG."""
    try:
        if slash_cmd == "/tools":
            sel_provider, sel_model = generator._resolve_backend(request.llm_provider, request.llm_model)
            return run_llm_tool_calling_round(
                query=effective_query,
                provider=sel_provider,
                model=sel_model,
                ollama_host=OLLAMA_HOST,
                lmstudio_client=generator.client,
            )
        if slash_cmd and slash_cmd != "/rag":
            return execute_slash_command(slash_cmd, effective_query)
    except Exception as e:
        logger.warning(f"Stage 0 (Web Tools {slash_cmd}) lỗi, tiếp tục với RAG: {e}")
    return None, []


def _merge_dedup_results(primary: list[dict], secondary: list[dict], limit: int) -> list[dict]:
    """Gộp kết quả truy xuất đã rewrite với kết quả tìm kiếm sơ bộ theo chunk_id, giữ score cao hơn."""
    merged: dict[str, dict] = {}
    for item in primary:
        cid = item.get("chunk_id")
        if not cid:
            continue
        copy_item = dict(item)
        existing = merged.get(cid)
        if existing is None or copy_item.get("score", 0.0) > existing.get("score", 0.0):
            merged[cid] = copy_item
    for item in secondary:
        cid = item.get("chunk_id")
        if not cid:
            continue
        if cid not in merged:
            merged[cid] = dict(item)
    ordered = sorted(merged.values(), key=lambda x: x.get("score", 0.0), reverse=True)
    return ordered[:limit]


def _run_rag_stages_1_to_4(
    request: QueryRequest,
    effective_query: str,
    dense_r: DenseRetriever,
    sparse_r: SparseRetriever,
    graph_r: GraphExpander,
    reranker: CrossEncoderReranker,
    rewriter: QueryRewriter,
    cache: dict,
):
    """
    Chạy song song Stage 1 (PhoBERT + LLM Rewrite) và tìm kiếm sơ bộ trên câu gốc
    (Speculative Retrieval), sau đó Stage 2C (RRF) -> Stage 3 (Graph) -> Stage 4 (Rerank).
    """
    rule_query = rewriter._rule_normalize(effective_query)
    spec_limit = request.top_k * 4

    def _safe_rewrite():
        try:
            return rewriter.rewrite(
                effective_query,
                llm_provider=request.llm_provider,
                llm_model=request.llm_model,
            )
        except Exception as e:
            logger.warning(f"QueryRewriter lỗi, fallback về query gốc: {e}")
            return {
                "rewritten_query": effective_query,
                "specificity": _classify_specificity(effective_query),
                "rewrite_mode": "fallback",
            }

    # ─── Stage 1 + Speculative Stage 2A/2B song song ─────────
    with ThreadPoolExecutor(max_workers=3) as pool:
        rewrite_future = pool.submit(_safe_rewrite)
        spec_sparse_future = pool.submit(sparse_r.search, rule_query, spec_limit)
        spec_dense_future = pool.submit(dense_r.search, rule_query, spec_limit)

        rewritten = rewrite_future.result()
        spec_sparse = spec_sparse_future.result()
        spec_dense = spec_dense_future.result()

    retrieval_query = rewritten["rewritten_query"]
    specificity = rewritten["specificity"]
    rewrite_mode = rewritten.get("rewrite_mode", "rule")

    search_multiplier = 4 if specificity == "broad" else 2
    graph_depth = 2 if specificity == "broad" else 1
    target_k = request.top_k * search_multiplier
    logger.info(
        f"Stage 1 + Speculative Retrieval done | rewrite={rewrite_mode} | specificity={specificity} | "
        f"multiplier={search_multiplier} | rewritten='{retrieval_query[:80]}'"
    )

    spec_sparse = spec_sparse[:target_k]
    spec_dense = spec_dense[:target_k]

    # Nếu LLM không đổi query so với rule_query, dùng luôn kết quả tìm kiếm sơ bộ (tiết kiệm 1 vòng Stage 2)
    if retrieval_query.strip().lower() == rule_query.strip().lower():
        sparse_results = spec_sparse
        dense_results = spec_dense
    else:
        with ThreadPoolExecutor(max_workers=2) as pool:
            sparse_future = pool.submit(sparse_r.search, retrieval_query, target_k)
            dense_future = pool.submit(dense_r.search, retrieval_query, target_k)
            rw_sparse = sparse_future.result()
            rw_dense = dense_future.result()
        sparse_results = _merge_dedup_results(rw_sparse, spec_sparse, target_k)
        dense_results = _merge_dedup_results(rw_dense, spec_dense, target_k)

    enriched_dense = []
    for res in dense_results:
        item = dict(res)
        cached = cache.get(item.get("chunk_id"))
        if cached:
            item["content"] = cached.get("content", "")
            item.setdefault("metadata", cached.get("metadata", {}))
        enriched_dense.append(item)
    dense_results = enriched_dense

    logger.info(f"Stage 2 done | dense={len(dense_results)}, sparse={len(sparse_results)}")

    # ─── Stage 2C: RRF Fusion ────────────────────────────────
    fused = reciprocal_rank_fusion(
        dense_results=dense_results,
        sparse_results=sparse_results,
        top_k=target_k
    )
    logger.info(f"Stage 2C (RRF) done | fused={len(fused)}")

    # ─── Stage 3: Legal Graph Expansion ──────────────────────
    if request.enable_graph and fused:
        top_doc_ids = list(set(r["doc_id"] for r in fused if r.get("doc_id")))
        related = graph_r.get_related_documents(doc_ids=top_doc_ids, depth=graph_depth)
        logger.info(f"Stage 3 (Graph depth={graph_depth}) done | related_docs={len(related)}")

    # ─── Stage 4: Cross-Encoder Re-ranking ───────────────────
    reranked = reranker.rerank(
        query=retrieval_query,
        chunks=fused,
        top_k=request.top_k
    )
    logger.info(f"Stage 4 (Rerank) done | top_k={len(reranked)}")
    return reranked


def _run_retrieval_pipeline(request: QueryRequest):
    """Chạy song song Stage 0 (slash/web tools) và Stage 1–4 (RAG), dùng chung cho /query và /query/stream."""
    dense_r, sparse_r, graph_r, reranker, generator, rewriter, cache = _get_retrievers()

    slash_cmd, clean_query = parse_slash_command(request.query, request.slash_command)
    effective_query = clean_query or request.query

    has_web_stage = bool(slash_cmd and slash_cmd != "/rag")
    if has_web_stage:
        t0 = time.time()
        with ThreadPoolExecutor(max_workers=2) as pool:
            stage0_future = pool.submit(_run_stage0_web_tools, request, slash_cmd, effective_query, generator)
            rag_future = pool.submit(
                _run_rag_stages_1_to_4,
                request,
                effective_query,
                dense_r,
                sparse_r,
                graph_r,
                reranker,
                rewriter,
                cache,
            )
            extra_web_context, raw_tool_outputs = stage0_future.result()
            reranked = rag_future.result()
        logger.info(f"Parallel Stage 0 ({slash_cmd}) + Stage 1–4 done in {time.time() - t0:.2f}s")
    else:
        extra_web_context, raw_tool_outputs = None, []
        reranked = _run_rag_stages_1_to_4(
            request,
            effective_query,
            dense_r,
            sparse_r,
            graph_r,
            reranker,
            rewriter,
            cache,
        )

    results = [
        RetrievedChunk(
            chunk_id=doc.get("chunk_id", ""),
            doc_id=doc.get("doc_id", ""),
            dieu=str(doc.get("dieu") or ""),
            content=doc.get("content", ""),
            score=doc.get("rerank_score", doc.get("rrf_score", 0.0)),
            metadata=doc.get("metadata", {})
        )
        for doc in reranked
    ]
    tool_calls = serialize_tool_calls_for_response(raw_tool_outputs)
    return generator, effective_query, reranked, results, extra_web_context, tool_calls


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post("/query/stream")
def query_legal_documents_stream(request: QueryRequest):
    """Stream SSE gồm tool_calls, sources, thinking tokens trực tiếp và answer tokens."""
    def event_stream():
        start_time = time.time()
        generator, effective_query, reranked, results, extra_web_context, tool_calls = _run_retrieval_pipeline(request)

        if tool_calls:
            yield _sse({"type": "tools", "tool_calls": tool_calls})

        yield _sse({
            "type": "sources",
            "results": [r.model_dump() for r in results],
            "time_taken": time.time() - start_time,
        })

        client_history = [h.model_dump() for h in request.history] if request.history else None
        for ev in generator.generate_stream_events(
            query=effective_query,
            chunks=reranked,
            llm_provider=request.llm_provider,
            llm_model=request.llm_model,
            thinking=request.thinking,
            extra_system_context=extra_web_context,
            history=client_history,
            session_id=request.session_id,
        ):
            ev_type = ev.get("type")
            if ev_type == "thinking":
                yield _sse({"type": "thinking", "delta": ev.get("delta", "")})
            elif ev_type == "content":
                yield _sse({"type": "content", "delta": ev.get("delta", "")})
            elif ev_type == "done":
                # Trả ngay câu trả lời Stage 5 cho client (không chặn chờ Stage 6),
                # sau đó chạy Stage 6 bất đồng bộ và đẩy tiếp event "citation".
                answer = ev.get("answer")
                yield _sse({
                    "type": "done",
                    "answer": answer,
                    "citation_report": None,
                    "llm_answer_original": None,
                    "thinking_content": ev.get("thinking"),
                    "model_used": f"{ev.get('provider')}/{ev.get('model')}",
                    "tool_calls": tool_calls,
                    "time_taken": time.time() - start_time,
                    "citation_pending": bool(answer),
                })

                citation_stage = run_citation_stage(
                    query=effective_query,
                    answer=answer,
                    chunks=reranked,
                    generator=generator,
                    reranker=_reranker,
                    session_id=request.session_id,
                    llm_provider=ev.get("provider"),
                    llm_model=ev.get("model"),
                )
                if citation_stage:
                    yield _sse({
                        "type": "citation",
                        "citation_report": citation_stage["report"],
                        "answer": citation_stage["final_answer"],
                        "llm_answer_original": citation_stage["original_answer"],
                        "time_taken": time.time() - start_time,
                    })

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/query", response_model=QueryResponse)
async def query_legal_documents(request: QueryRequest):
    start_time = time.time()
    generator, effective_query, reranked, results, extra_web_context, tool_calls = _run_retrieval_pipeline(request)

    # ─── Stage 5: LLM Generator ───────────────────────────────
    client_history = [h.model_dump() for h in request.history] if request.history else None
    gen_result = generator.generate_detailed(
        query=effective_query,
        chunks=reranked,
        llm_provider=request.llm_provider,
        llm_model=request.llm_model,
        thinking=request.thinking,
        extra_system_context=extra_web_context,
        history=client_history,
        session_id=request.session_id,
    )
    llm_answer = gen_result.get("answer")
    thinking_content = gen_result.get("thinking")
    model_used = f"{gen_result.get('provider')}/{gen_result.get('model')}"
    if llm_answer:
        logger.info(f"Stage 5 (Generator) done | model={model_used} | answer_len={len(llm_answer)} chars")
    else:
        logger.warning("Stage 5 (Generator) returned None — LLM không khả dụng hoặc context rỗng.")

    # ─── Stage 6: Citation Verification (+ sửa một lần nếu có trích dẫn sai) ──
    # Không bao giờ raise: lỗi/tắt → citation_stage=None, câu trả lời Stage 5 giữ nguyên.
    citation_stage = run_citation_stage(
        query=effective_query,
        answer=llm_answer,
        chunks=reranked,
        generator=generator,
        reranker=_reranker,
        session_id=request.session_id,
        llm_provider=gen_result.get("provider"),
        llm_model=gen_result.get("model"),
    )
    llm_answer_original = None
    if citation_stage:
        llm_answer_original = citation_stage["original_answer"]
        llm_answer = citation_stage["final_answer"]

    return QueryResponse(
        query=request.query,
        results=results,
        llm_answer=llm_answer,
        thinking_content=thinking_content,
        model_used=model_used,
        tool_calls=tool_calls,
        time_taken=time.time() - start_time,
        citation_report=citation_stage["report"] if citation_stage else None,
        llm_answer_original=llm_answer_original,
    )

