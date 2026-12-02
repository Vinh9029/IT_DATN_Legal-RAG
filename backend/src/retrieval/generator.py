"""
Stage 5: LLM Generator — Sinh câu trả lời pháp lý từ context đã Rerank.

Nhận top-K chunks sau Reranker, xây dựng system prompt chuyên pháp lý,
gửi đến LLM và trả về câu trả lời.

Backend được hỗ trợ:
- LM Studio / OpenAI-compatible (local, mặc định — vd: Qwen 2.5 Instruct)
- Ollama Local LLM (chạy qwen3:4b + Thinking mode)
- Google Gemini API (cloud, free-tier, ưu tiên nếu GEMINI_API_KEY được set)

Thiết kế:
- Không dùng LangChain (kiểm soát prompt trực tiếp, dễ debug cho nghiên cứu)
- Hỗ trợ streaming (generator) và non-streaming (một lần)
- Fallback an toàn: nếu LLM lỗi → trả về None thay vì raise
- Context window budget: mỗi chunk bị cắt theo MAX_CHUNK_CHARS
"""

import os
import re
from typing import List, Dict, Any, Optional, Iterator, Tuple
from openai import OpenAI, APIError, APIConnectionError
from loguru import logger

# Ollama Local LLM SDK (dùng cho qwen3:4b + Thinking mode)
try:
    import ollama as ollama_sdk
    _OLLAMA_AVAILABLE = True
except ImportError:
    ollama_sdk = None
    _OLLAMA_AVAILABLE = False

# Google Gemini SDK (chuẩn mới google-genai, thay thế google-generativeai đã deprecated)
try:
    from google import genai
    from google.genai import types as genai_types
    _GEMINI_AVAILABLE = True
except ImportError:
    _GEMINI_AVAILABLE = False
    logger.warning(
        "google-genai chưa được cài đặt. Gemini backend không khả dụng. "
        "Chạy: pip install google-genai"
    )

# ── Prompt Templates ──────────────────────────────────────────────────────────

SYSTEM_PROMPT = """Bạn là chuyên gia tư vấn pháp lý Việt Nam — am hiểu sâu pháp luật, diễn đạt rõ ràng và gần gũi với người dùng không chuyên.

## Nguyên tắc tư duy (IRAC nội bộ)
Trước khi trả lời, hãy tự phân tích theo khung IRAC trong đầu:
- **Issue**: Câu hỏi thực sự đang hỏi vấn đề pháp lý gì?
- **Rule**: Điều khoản nào trong [CONTEXT] áp dụng trực tiếp?
- **Application**: Quy định đó giải quyết tình huống cụ thể này ra sao?
- **Conclusion**: Kết luận pháp lý là gì?

## Cách trình bày câu trả lời (linh hoạt theo độ phức tạp)

**Câu hỏi đơn giản / tra cứu nhanh** (ví dụ: "mức phạt là bao nhiêu?", "điều kiện X là gì?"):
→ Trả lời trực tiếp, súc tích 2–4 câu. Trích dẫn điều khoản gọn trong câu. Không cần đặt heading.

**Câu hỏi tình huống / tranh chấp / phân tích** (ví dụ: "trường hợp này có vi phạm không?", "ai chịu trách nhiệm?"):
→ Dùng cấu trúc rõ ràng hơn, có thể đặt tiêu đề từng phần nếu cần.
→ Phân tích từng yếu tố cấu thành, đối chiếu với điều khoản, rồi kết luận.

**Câu hỏi so sánh / nhiều phương án** (ví dụ: "khác nhau thế nào?", "áp dụng luật nào?"):
→ Có thể dùng danh sách hoặc bảng để so sánh rõ ràng.

## Quy tắc bất biến
- Trả lời bằng tiếng Việt, ngôn ngữ chuyên nghiệp nhưng dễ hiểu.
- Trích dẫn chính xác: số điều, khoản, điểm + tên văn bản pháp lý từ [CONTEXT].
- Nếu [CONTEXT] không đủ thông tin → thành thật nói: *"Tôi không tìm thấy điều khoản phù hợp trong cơ sở dữ liệu hiện tại"* và gợi ý hướng tra cứu thêm nếu có thể.
- TUYỆT ĐỐI không bịa đặt hoặc suy diễn điều luật ngoài [CONTEXT]."""

CONTEXT_TEMPLATE = """[CONTEXT — Các điều khoản pháp luật liên quan]
{chunks}

[CÂU HỎI]
{query}

[YÊU CẦU]
Dựa vào các điều khoản trong [CONTEXT], hãy trả lời câu hỏi trên.
Trích dẫn chính xác số điều, khoản, điểm và tên văn bản pháp lý khi lập luận."""

# Giới hạn ký tự mỗi chunk để tránh vượt context window
MAX_CHUNK_CHARS = 2048
# Số chunk tối đa đưa vào context (tránh quá dài)
MAX_CONTEXT_CHUNKS= 10
# Đoạn văn ngắn hơn mức này (gạch đầu dòng rỗng, tiêu đề) không tính khi dò lặp
MIN_LOOP_PARAGRAPH_CHARS = 40


def split_thinking_tags(text: str) -> Tuple[Optional[str], str]:
    """Tách nội dung trong thẻ <think>...</think> (nếu có) khỏi câu trả lời chính."""
    if not text:
        return None, ""
    think_blocks: List[str] = []

    def _collect(match: re.Match) -> str:
        inner = match.group(1).strip()
        if inner:
            think_blocks.append(inner)
        return ""

    cleaned = re.sub(r"<think>(.*?)</think>", _collect, text, flags=re.DOTALL | re.IGNORECASE)
    # Trường hợp model cắt giữa chừng trước khi đóng </think>
    if "<think>" in cleaned.lower():
        parts = re.split(r"<think>", cleaned, maxsplit=1, flags=re.IGNORECASE)
        cleaned = parts[0]
        if len(parts) > 1 and parts[1].strip():
            think_blocks.append(parts[1].strip())

    thinking = "\n\n".join(think_blocks).strip() if think_blocks else None
    return thinking, cleaned.strip()


def find_loop_cut(text: str) -> Optional[int]:
    """
    Model nhỏ ở temperature thấp đôi khi lặp nguyên một khối đến hết max_tokens.
    Trả về vị trí bắt đầu khối lặp (để cắt), hoặc None nếu không lặp.
    Chỉ tính là lặp khi >= 2 đoạn dài liên tiếp trùng nguyên văn và đúng thứ tự với
    một khối trước đó — một tiêu đề lặp lại giữa các phần không bị coi là lặp.
    """
    keys: List[str] = []
    starts: List[int] = []
    pos = 0
    for para in text.split("\n"):
        key = " ".join(para.split()).strip("•*-– ").lower()
        if len(key) >= MIN_LOOP_PARAGRAPH_CHARS:
            keys.append(key)
            starts.append(pos)
        pos += len(para) + 1

    for i in range(1, len(keys) - 1):
        for j in range(i):
            if keys[j] == keys[i] and keys[j + 1] == keys[i + 1]:
                return starts[i]
    return None


class LegalGenerator:
    """
    Stage 5: Dùng LLM để sinh câu trả lời pháp lý từ top-K chunks đã rerank.

    Hỗ trợ 3 backend:
    - LM Studio / OpenAI-compatible (local, mặc định — vd: Qwen 2.5 Instruct)
    - Ollama Local LLM (chạy qwen3:4b + Thinking mode)
    - Gemini (Google Cloud free-tier): ưu tiên mặc định khi GEMINI_API_KEY được set

    Sử dụng trong query router sau Stage 4 (Reranker).
    """

    # Số lượt hội thoại (user+assistant) tối đa được giữ lại
    MAX_HISTORY_TURNS = 10

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        temperature: float = 0.1,
        max_tokens: int = 1024,
        timeout: float = 60.0,
        # Gemini config (ưu tiên nếu được cung cấp hoặc có trong env)
        gemini_api_key: Optional[str] = None,
        gemini_model: Optional[str] = None,
        # Ollama config (cho qwen3:4b + Thinking mode)
        ollama_host: Optional[str] = None,
        ollama_model: Optional[str] = None,
    ):
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self._timeout = timeout
        self._ollama_host = ollama_host or os.getenv("OLLAMA_HOST", "http://localhost:11434")
        self._ollama_model = ollama_model or os.getenv("OLLAMA_MODEL_NAME", "qwen3:4b")

        # ── Conversation history (sliding window) ──
        # Mỗi phần tử: {"role": "user"|"assistant", "content": str}
        self._history: List[Dict[str, str]] = []

        # Luôn giữ OpenAI-compatible client cho LM Studio để user có thể chọn linh hoạt ở UI
        self.client = OpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=timeout,
        )

        # ── Chọn backend mặc định: Gemini ưu tiên nếu có key ──────────────
        _gemini_key = gemini_api_key or os.getenv("GEMINI_API_KEY", "")
        _gemini_model = gemini_model or os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

        if _gemini_key and _GEMINI_AVAILABLE:
            self._gemini_client = genai.Client(api_key=_gemini_key)
            self._gemini_config = genai_types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=temperature,
                max_output_tokens=max_tokens,
            )
            self._backend = "gemini"
            self._gemini_model_name = _gemini_model
            logger.info(
                f"LegalGenerator khởi tạo | default_backend=Gemini | model={_gemini_model} | "
                f"temperature={temperature} | max_output_tokens={max_tokens}"
            )
        else:
            if _gemini_key and not _GEMINI_AVAILABLE:
                logger.warning(
                    "GEMINI_API_KEY được set nhưng google-genai chưa cài. "
                    "Fallback sang LM Studio. Chạy: pip install google-genai"
                )
            self._gemini_client = None
            self._backend = "lmstudio"
            logger.info(
                f"LegalGenerator khởi tạo | default_backend=LMStudio | model={model} | "
                f"ollama_model={self._ollama_model} | base_url={base_url}"
            )

    # ── Conversation History Management ──────────────────────────────────────

    def add_to_history(self, user_msg: str, assistant_msg: str) -> None:
        """
        Thêm một lượt hội thoại vào history.
        Giữ tối đa MAX_HISTORY_TURNS lượt (sliding window).
        """
        self._history.append({"role": "user", "content": user_msg})
        self._history.append({"role": "assistant", "content": assistant_msg})
        # Giữ tối đa MAX_HISTORY_TURNS lượt (mỗi lượt = 2 messages: user + assistant)
        max_messages = self.MAX_HISTORY_TURNS * 2
        if len(self._history) > max_messages:
            self._history = self._history[-max_messages:]
            logger.debug(
                f"History trimmed → giữ {self.MAX_HISTORY_TURNS} lượt gần nhất "
                f"({max_messages} messages)"
            )

    def clear_history(self) -> None:
        """Xóa toàn bộ lịch sử hội thoại (dùng khi bắt đầu phiên mới)."""
        self._history.clear()
        logger.info("Conversation history đã được xóa.")

    @property
    def history_turns(self) -> int:
        """Số lượt hội thoại hiện đang lưu trong history."""
        return len(self._history) // 2

    # ── Context Builder ───────────────────────────────────────────────────────

    def _build_context(self, chunks: List[Dict[str, Any]]) -> str:
        """
        Xây dựng chuỗi context từ danh sách chunks đã rerank.
        Mỗi chunk được format với số điều + tên văn bản + nội dung.
        """
        parts = []
        for i, chunk in enumerate(chunks[:MAX_CONTEXT_CHUNKS], start=1):
            dieu = chunk.get("dieu") or ""
            doc_id = chunk.get("doc_id", "")
            content = (chunk.get("content") or "").strip()
            meta = chunk.get("metadata") or {}
            so_hieu = meta.get("so_hieu", doc_id)
            loai_vb = meta.get("loai_van_ban", "")

            # Tiêu đề nguồn
            source_label = f"{loai_vb} {so_hieu}".strip() if loai_vb else so_hieu
            header = f"[{i}] {source_label}"
            if dieu:
                header += f" — {dieu}"

            # Cắt content nếu quá dài
            if len(content) > MAX_CHUNK_CHARS:
                content = content[:MAX_CHUNK_CHARS] + "..."

            score = chunk.get("rerank_score", chunk.get("rrf_score", 0.0))
            parts.append(f"{header}\n{content}\n(relevance: {score:.3f})")

        return "\n\n---\n\n".join(parts) if parts else "(Không có điều khoản liên quan)"

    def _build_user_prompt(
        self,
        query: str,
        chunks: List[Dict[str, Any]],
        extra_system_context: Optional[str] = None,
    ) -> str:
        """Xây dựng user prompt từ RAG context và ngữ cảnh web/tool (nếu có)."""
        context_str = self._build_context(chunks)
        if extra_system_context:
            context_str = f"{context_str}\n\n[THÔNG TIN TRA CỨU TRỰC TUYẾN]\n{extra_system_context}"
        return CONTEXT_TEMPLATE.format(chunks=context_str, query=query)

    def _build_messages(
        self,
        query: str,
        chunks: List[Dict[str, Any]],
        include_history: bool = True,
        thinking: bool = False,
        extra_system_context: Optional[str] = None,
        provider: str = "lmstudio",
    ) -> List[Dict[str, str]]:
        """
        Xây dựng danh sách messages theo định dạng OpenAI / Ollama Chat.
        Chèn conversation history (nếu có) giữa system prompt và câu hỏi hiện tại.
        """
        user_content = self._build_user_prompt(query, chunks, extra_system_context=extra_system_context)
        sys_prompt = SYSTEM_PROMPT
        if thinking and provider == "lmstudio":
            sys_prompt += (
                "\n\n## Chế độ Thinking\n"
                "Hãy trình bày ngắn gọn bước suy luận IRAC bên trong cặp thẻ <think>...</think> "
                "trước khi viết câu trả lời chính thức bên ngoài."
            )

        messages: List[Dict[str, str]] = [{"role": "system", "content": sys_prompt}]

        if include_history and self._history:
            messages.extend(self._history)
            logger.debug(f"Đã chèn {self.history_turns} lượt hội thoại vào messages.")

        messages.append({"role": "user", "content": user_content})
        return messages

    def _resolve_backend(
        self,
        llm_provider: Optional[str] = None,
        llm_model: Optional[str] = None,
    ) -> Tuple[str, str]:
        """Xác định (provider, model) cho request hiện tại."""
        provider = (llm_provider or self._backend or "lmstudio").strip().lower()
        if provider == "ollama":
            model = (llm_model or self._ollama_model or "qwen3:4b").strip()
            return "ollama", model
        if provider == "gemini" and self._gemini_client is not None:
            model = (llm_model or self._gemini_model_name).strip()
            return "gemini", model
        model = (llm_model or self.model).strip()
        return "lmstudio", model

    # ── Gemini Backend ────────────────────────────────────────────────────────

    def _generate_gemini(
        self,
        query: str,
        chunks: List[Dict[str, Any]],
        extra_system_context: Optional[str] = None,
    ) -> Optional[str]:
        """Sinh câu trả lời qua Gemini API (non-streaming)."""
        user_prompt = self._build_user_prompt(query, chunks, extra_system_context=extra_system_context)
        try:
            response = self._gemini_client.models.generate_content(
                model=self._gemini_model_name,
                contents=user_prompt,
                config=self._gemini_config,
            )
            text = response.text.strip() if response.text else ""
            if not text:
                logger.warning("Gemini trả về response rỗng.")
                return None
            return text
        except Exception as e:
            logger.error(f"Gemini generate lỗi: {e}")
            return None

    def _generate_stream_gemini(
        self,
        query: str,
        chunks: List[Dict[str, Any]],
        extra_system_context: Optional[str] = None,
    ) -> Iterator[str]:
        """Sinh câu trả lời qua Gemini API (streaming)."""
        user_prompt = self._build_user_prompt(query, chunks, extra_system_context=extra_system_context)
        try:
            for chunk_resp in self._gemini_client.models.generate_content_stream(
                model=self._gemini_model_name,
                contents=user_prompt,
                config=self._gemini_config,
            ):
                if chunk_resp.text:
                    yield chunk_resp.text
        except Exception as e:
            logger.error(f"Gemini stream lỗi: {e}")

    # ── Ollama Backend (qwen3:4b + Thinking) ──────────────────────────────────

    def _iter_ollama_events(
        self,
        query: str,
        chunks: List[Dict[str, Any]],
        model: str,
        thinking: bool = False,
        extra_system_context: Optional[str] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Stream từng sự kiện thinking/content từ Ollama Local LLM (qwen3:4b)."""
        if not _OLLAMA_AVAILABLE or ollama_sdk is None:
            logger.error("Thư viện ollama chưa được cài đặt. Chạy: pip install ollama")
            yield {"type": "done", "answer": None, "thinking": None, "provider": "ollama", "model": model}
            return

        messages = self._build_messages(
            query,
            chunks,
            include_history=True,
            thinking=thinking,
            extra_system_context=extra_system_context,
            provider="ollama",
        )
        token_budget = max(self.max_tokens, 3072) if thinking else self.max_tokens
        options = {
            "temperature": self.temperature,
            "num_predict": token_budget,
        }

        try:
            client = ollama_sdk.Client(host=self._ollama_host)
            try:
                stream = client.chat(
                    model=model,
                    messages=messages,
                    stream=True,
                    think=thinking,
                    options=options,
                )
            except TypeError:
                stream = client.chat(
                    model=model,
                    messages=messages,
                    stream=True,
                    options=options,
                )

            thinking_parts: List[str] = []
            content = ""
            for event in stream:
                msg = getattr(event, "message", None) or (event.get("message") if isinstance(event, dict) else None)
                if not msg:
                    continue
                t_piece = getattr(msg, "thinking", None) if not isinstance(msg, dict) else msg.get("thinking")
                if t_piece:
                    thinking_parts.append(t_piece)
                    if thinking:
                        yield {"type": "thinking", "delta": t_piece}
                c_piece = getattr(msg, "content", None) if not isinstance(msg, dict) else msg.get("content")
                if c_piece:
                    content += c_piece
                    yield {"type": "content", "delta": c_piece}
                    if "\n" in c_piece:
                        cut = find_loop_cut(content)
                        if cut is not None:
                            logger.warning(f"Ollama: phát hiện lặp khối ở ký tự {cut} → dừng sinh và cắt.")
                            content = content[:cut]
                            break

            cut = find_loop_cut(content)
            if cut is not None:
                content = content[:cut]

            inline_think, clean_answer = split_thinking_tags(content)
            combined_think = "".join(thinking_parts).strip() or inline_think

            if not clean_answer:
                logger.warning("Generator (Ollama): trả về content rỗng.")
                yield {
                    "type": "done",
                    "answer": None,
                    "thinking": combined_think if thinking else None,
                    "provider": "ollama",
                    "model": model,
                }
                return

            self.add_to_history(query, clean_answer)
            logger.info(
                f"Stage 5 done (Ollama/{model}) | answer_len={len(clean_answer)} chars | "
                f"thinking={'yes' if combined_think else 'no'} | history={self.history_turns}/{self.MAX_HISTORY_TURNS}"
            )
            yield {
                "type": "done",
                "answer": clean_answer,
                "thinking": combined_think if thinking else None,
                "provider": "ollama",
                "model": model,
            }
        except Exception as e:
            logger.error(f"Generator (Ollama/{model}) lỗi tại {self._ollama_host}: {e}")
            yield {"type": "done", "answer": None, "thinking": None, "provider": "ollama", "model": model}

    # ── LM Studio Backend ─────────────────────────────────────────────────────

    def _iter_lmstudio_events(
        self,
        query: str,
        chunks: List[Dict[str, Any]],
        model: str,
        thinking: bool = False,
        extra_system_context: Optional[str] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Stream từng sự kiện content từ LM Studio OpenAI-compatible API."""
        messages = self._build_messages(
            query,
            chunks,
            include_history=True,
            thinking=thinking,
            extra_system_context=extra_system_context,
            provider="lmstudio",
        )
        token_budget = max(self.max_tokens, 3072) if thinking else self.max_tokens
        try:
            stream = self.client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=self.temperature,
                max_tokens=token_budget,
                stream=True,
            )

            content = ""
            for chunk_event in stream:
                delta = chunk_event.choices[0].delta if chunk_event.choices else None
                if not (delta and delta.content):
                    continue
                content += delta.content
                yield {"type": "content", "delta": delta.content}
                if "\n" in delta.content:
                    cut = find_loop_cut(content)
                    if cut is not None:
                        logger.warning(f"Generator: phát hiện lặp khối ở ký tự {cut} → dừng sinh và cắt.")
                        content = content[:cut]
                        stream.close()
                        break
            else:
                cut = find_loop_cut(content)
                if cut is not None:
                    content = content[:cut]

            think_block, clean_answer = split_thinking_tags(content)
            if not clean_answer:
                logger.warning("Generator: LLM trả về content rỗng.")
                yield {
                    "type": "done",
                    "answer": None,
                    "thinking": think_block if thinking else None,
                    "provider": "lmstudio",
                    "model": model,
                }
                return

            self.add_to_history(query, clean_answer)
            logger.info(
                f"Stage 5 done (LMStudio/{model}) | answer_len={len(clean_answer)} chars | "
                f"history={self.history_turns}/{self.MAX_HISTORY_TURNS} turns"
            )
            yield {
                "type": "done",
                "answer": clean_answer,
                "thinking": think_block if thinking else None,
                "provider": "lmstudio",
                "model": model,
            }

        except APIConnectionError as e:
            logger.error(f"Generator: Không kết nối được LLM ({self.client.base_url}): {e}")
            yield {"type": "done", "answer": None, "thinking": None, "provider": "lmstudio", "model": model}
        except APIError as e:
            logger.error(f"Generator: LLM API lỗi (status={e.status_code}): {e.message}")
            yield {"type": "done", "answer": None, "thinking": None, "provider": "lmstudio", "model": model}
        except Exception as e:
            logger.error(f"Generator: Lỗi không xác định: {e}")
            yield {"type": "done", "answer": None, "thinking": None, "provider": "lmstudio", "model": model}

    # ── Unified Streaming Events & Non-streaming Generate ─────────────────────

    def generate_stream_events(
        self,
        query: str,
        chunks: List[Dict[str, Any]],
        llm_provider: Optional[str] = None,
        llm_model: Optional[str] = None,
        thinking: bool = False,
        extra_system_context: Optional[str] = None,
    ) -> Iterator[Dict[str, Any]]:
        """
        Stream có cấu trúc gồm các event:
        - {"type": "thinking", "delta": str}
        - {"type": "content", "delta": str}
        - {"type": "done", "answer": Optional[str], "thinking": Optional[str], "provider": str, "model": str}
        """
        provider, target_model = self._resolve_backend(llm_provider, llm_model)
        if not chunks and not extra_system_context:
            logger.warning("Generator: không có chunks → bỏ qua generation.")
            yield {"type": "done", "answer": None, "thinking": None, "provider": provider, "model": target_model}
            return

        logger.info(
            f"Stage 5 Generate | backend={provider} | model={target_model} | thinking={thinking} | "
            f"query='{query[:60]}...' | chunks={min(len(chunks), MAX_CONTEXT_CHUNKS)}"
        )

        if provider == "gemini":
            parts: List[str] = []
            for delta in self._generate_stream_gemini(query, chunks, extra_system_context=extra_system_context):
                parts.append(delta)
                yield {"type": "content", "delta": delta}
            answer = "".join(parts).strip() or None
            yield {"type": "done", "answer": answer, "thinking": None, "provider": provider, "model": target_model}
            return

        if provider == "ollama":
            yield from self._iter_ollama_events(
                query=query,
                chunks=chunks,
                model=target_model,
                thinking=thinking,
                extra_system_context=extra_system_context,
            )
            return

        yield from self._iter_lmstudio_events(
            query=query,
            chunks=chunks,
            model=target_model,
            thinking=thinking,
            extra_system_context=extra_system_context,
        )

    def generate_detailed(
        self,
        query: str,
        chunks: List[Dict[str, Any]],
        llm_provider: Optional[str] = None,
        llm_model: Optional[str] = None,
        thinking: bool = False,
        extra_system_context: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Sinh câu trả lời pháp lý kèm metadata (answer, thinking, provider, model).
        """
        final_event: Dict[str, Any] = {"answer": None, "thinking": None, "provider": "", "model": ""}
        for ev in self.generate_stream_events(
            query=query,
            chunks=chunks,
            llm_provider=llm_provider,
            llm_model=llm_model,
            thinking=thinking,
            extra_system_context=extra_system_context,
        ):
            if ev.get("type") == "done":
                final_event = {
                    "answer": ev.get("answer"),
                    "thinking": ev.get("thinking"),
                    "provider": ev.get("provider"),
                    "model": ev.get("model"),
                }
        return final_event

    def generate(
        self,
        query: str,
        chunks: List[Dict[str, Any]],
        llm_provider: Optional[str] = None,
        llm_model: Optional[str] = None,
        thinking: bool = False,
        extra_system_context: Optional[str] = None,
    ) -> Optional[str]:
        """
        Sinh câu trả lời pháp lý (non-streaming), tương thích ngược trả về chuỗi hoặc None.
        """
        result = self.generate_detailed(
            query=query,
            chunks=chunks,
            llm_provider=llm_provider,
            llm_model=llm_model,
            thinking=thinking,
            extra_system_context=extra_system_context,
        )
        return result.get("answer")

    # ── Streaming Generate ────────────────────────────────────────────────────

    def generate_stream(
        self,
        query: str,
        chunks: List[Dict[str, Any]],
        llm_provider: Optional[str] = None,
        llm_model: Optional[str] = None,
        thinking: bool = False,
        extra_system_context: Optional[str] = None,
    ) -> Iterator[str]:
        """
        Sinh câu trả lời pháp lý theo từng token (streaming).
        Hỗ trợ LM Studio, Ollama (qwen3:4b) và Gemini.
        """
        for ev in self.generate_stream_events(
            query=query,
            chunks=chunks,
            llm_provider=llm_provider,
            llm_model=llm_model,
            thinking=thinking,
            extra_system_context=extra_system_context,
        ):
            if ev.get("type") == "content" and ev.get("delta"):
                yield ev["delta"]

