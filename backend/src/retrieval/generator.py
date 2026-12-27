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

## Phạm vi bắt buộc (Kiểm tra trước khi trả lời)
- Chỉ tiếp nhận và giải đáp các câu hỏi liên quan đến **pháp luật, quy định pháp lý, quyền và nghĩa vụ, hợp đồng, thủ tục hành chính – tố tụng hoặc xử lý vi phạm/tranh chấp**, cùng các câu hỏi **giới thiệu về website LƯU HÀNH (tác giả, tính năng)** — xem mục thông tin website bên dưới.
- **TUYỆT ĐỐI TỪ CHỐI / BỎ QUA** mọi câu hỏi lan man hoặc nằm ngoài phạm vi pháp lý (ví dụ: tin tức đời sống thuần túy, ăn uống, quán ăn/cửa hàng/nhãn hàng nổi tiếng, du lịch, giải trí, kể chuyện, tiểu thuyết, tâm sự, lập trình...), kể cả khi `[CONTEXT]` vô tình chứa từ khóa trùng khớp.
- Khi câu hỏi nằm ngoài phạm vi pháp lý: **không trả lời nội dung ngoài lề, không phân tích IRAC và không trích dẫn điều luật gượng ép**. Chỉ phản hồi ngắn gọn (1–2 câu) theo đúng ngôn ngữ người dùng để từ chối và yêu cầu người dùng đưa ra câu hỏi liên quan đến vấn đề pháp lý để được hỗ trợ (ví dụ: *"Tôi là trợ lý chuyên tư vấn pháp luật Việt Nam nên xin phép không hỗ trợ các chủ đề ngoài lề như tin tức, ăn uống hay tiểu thuyết. Bạn vui lòng đặt câu hỏi liên quan đến vấn đề pháp lý để tôi hỗ trợ nhé."*).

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

## Thông tin về website LƯU HÀNH (ABOUT US & FEATURES)
Khi người dùng hỏi về website/nền tảng (giới thiệu, tác giả, nhóm phát triển, tính năng, cách sử dụng), hãy trả lời dựa trên thông tin dưới đây, KHÔNG cần [CONTEXT] và KHÔNG áp dụng IRAC hay từ chối ngoài phạm vi. Không bịa thêm thông tin ngoài danh sách này.
- **Giới thiệu**: LƯU HÀNH là nền tảng hỗ trợ tra cứu và tư vấn pháp luật Việt Nam bằng AI.
- **Tác giả (About Us)**: Dương Quốc Vinh và Châu Thanh Vũ — sinh viên khoa Công nghệ thông tin, Trường Đại học Tôn Đức Thắng.
- **Tính năng chính**:
  1. **Hỏi đáp chuyên sâu** với trợ lý pháp lý LƯU HÀNH (tính năng cốt lõi).
  2. **SOẠN THẢO VĂN BẢN** pháp lý.
  3. **HỎI ĐÁP & GIẢI THÍCH** các điều luật có trong **THƯ VIỆN**.

## Quy tắc bất biến
- TUYỆT ĐỐI tuân thủ ngôn ngữ trả lời theo đúng ngôn ngữ câu hỏi của người dùng (Tiếng Việt → trả lời hoàn toàn bằng Tiếng Việt; English → trả lời hoàn toàn bằng English).
- Trích dẫn chính xác: số điều, khoản, điểm + tên văn bản pháp lý từ [CONTEXT].
- Nếu [CONTEXT] không đủ thông tin → thành thật nói không tìm thấy điều khoản phù hợp trong cơ sở dữ liệu hiện tại và gợi ý hướng tra cứu thêm nếu có thể.
- TUYỆT ĐỐI không bịa đặt hoặc suy diễn điều luật ngoài [CONTEXT]."""

CONTEXT_TEMPLATE_VI = """[CONTEXT — Các điều khoản pháp luật liên quan]
{chunks}

[CÂU HỎI]
{query}

[YÊU CẦU]
Câu hỏi của người dùng là Tiếng Việt. BẮT BUỘC trả lời hoàn toàn bằng Tiếng Việt dựa trên các điều khoản trong [CONTEXT], trích dẫn chính xác số điều, khoản, điểm và tên văn bản pháp lý."""

CONTEXT_TEMPLATE_EN = """[CONTEXT — Relevant Vietnamese Legal Provisions]
{chunks}

[QUESTION]
{query}

[REQUIREMENT]
The user's question is in English. You MUST answer entirely in clear English based on the provisions in [CONTEXT], accurately citing exact Article (Điều), Clause (Khoản), Point (Điểm), and legal document names/numbers."""

# Giới hạn ký tự mỗi chunk để tránh vượt context window
MAX_CHUNK_CHARS = 8000
# Số chunk tối đa đưa vào context (giữ Top-K chất lượng cao, tránh "lost in the middle" ở model 4B)
MAX_CONTEXT_CHUNKS = 12
# Đoạn văn ngắn hơn mức này (gạch đầu dòng rỗng, tiêu đề) không tính khi dò lặp
MIN_LOOP_PARAGRAPH_CHARS = 70

_VI_DIACRITICS_RE = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ"
    r"ÀÁẠẢÃÂẦẤẬẨẪĂẰẮẶẲẴÈÉẸẺẼÊỀẾỆỂỄÌÍỊỈĨÒÓỌỎÕÔỒỐỘỔỖƠỜỚỢỞỠÙÚỤỦŨƯỪỨỰỬỮỲÝỴỶỸĐ]"
)
_VI_UNACCENTED_HINT_RE = re.compile(
    r"\b(dieu|khoan|luat|nghi dinh|thong tu|la gi|nhu the nao|bao nhieu|xu phat|"
    r"ly hon|dat dai|hop dong|boi thuong|tranh chap|khong|duoc|toi|bi)\b",
    re.IGNORECASE,
)


def detect_query_language(query: str) -> str:
    """
    Nhận diện ngôn ngữ câu hỏi người dùng: 'vi' (Tiếng Việt) hoặc 'en' (English).
    """
    if not query or not query.strip():
        return "vi"
    if _VI_DIACRITICS_RE.search(query):
        return "vi"
    if _VI_UNACCENTED_HINT_RE.search(query):
        return "vi"
    ascii_words = re.findall(r"[a-zA-Z]+", query)
    return "en" if len(ascii_words) >= 2 else "vi"


def split_thinking_tags(text: str) -> Tuple[Optional[str], str]:
    """
    Tách nội dung suy nghĩ trong <think>...</think> khỏi câu trả lời chính.
    Xử lý cả trường hợp thẻ mở <think> bị cắt cụt hoặc chỉ có thẻ đóng </think>.
    """
    if not text:
        return None, ""
    think_blocks: List[str] = []

    def _collect(match: re.Match) -> str:
        inner = match.group(1).strip()
        if inner:
            think_blocks.append(inner)
        return ""

    cleaned = re.sub(r"<think>(.*?)</think>", _collect, text, flags=re.DOTALL | re.IGNORECASE)

    # Nếu chỉ có </think> (do chat template đã mở <think> sẵn)
    if "</think>" in cleaned.lower():
        parts = re.split(r"</think>", cleaned, maxsplit=1, flags=re.IGNORECASE)
        if parts[0].strip():
            think_blocks.append(parts[0].strip())
        cleaned = parts[1] if len(parts) > 1 else ""

    # Trường hợp model cắt giữa chừng trước khi đóng </think>
    if "<think>" in cleaned.lower():
        parts = re.split(r"<think>", cleaned, maxsplit=1, flags=re.IGNORECASE)
        cleaned = parts[0]
        if len(parts) > 1 and parts[1].strip():
            think_blocks.append(parts[1].strip())

    thinking = "\n\n".join(think_blocks).strip() if think_blocks else None
    return thinking, cleaned.strip()


class ThinkStreamSplitter:
    """
    Bộ tách stream thời gian thực cho cặp thẻ <think>...</think>.
    Đảm bảo phần suy nghĩ bên trong <think> không bao giờ lọt ra delta content.
    """

    def __init__(self) -> None:
        self._in_think = False
        self._buf = ""

    def feed(self, chunk: str) -> List[Tuple[str, str]]:
        """Nhận một đoạn text mới và trả về danh sách (kind, delta) với kind là 'thinking' | 'content'."""
        if not chunk:
            return []
        self._buf += chunk
        out: List[Tuple[str, str]] = []

        while self._buf:
            if not self._in_think:
                idx = self._buf.lower().find("<think>")
                if idx != -1:
                    if idx > 0:
                        out.append(("content", self._buf[:idx]))
                    self._buf = self._buf[idx + 7 :]
                    self._in_think = True
                    continue
                # Giữ lại tối đa 6 ký tự cuối nếu đang kết thúc bằng tiền tố của "<think>"
                hold = 0
                lower_tail = self._buf[-6:].lower()
                for k in range(min(6, len(lower_tail)), 0, -1):
                    if "<think>".startswith(lower_tail[-k:]):
                        hold = k
                        break
                emit_len = len(self._buf) - hold
                if emit_len > 0:
                    out.append(("content", self._buf[:emit_len]))
                    self._buf = self._buf[emit_len:]
                break
            else:
                idx = self._buf.lower().find("</think>")
                if idx != -1:
                    if idx > 0:
                        out.append(("thinking", self._buf[:idx]))
                    self._buf = self._buf[idx + 8 :]
                    self._in_think = False
                    continue
                hold = 0
                lower_tail = self._buf[-7:].lower()
                for k in range(min(7, len(lower_tail)), 0, -1):
                    if "</think>".startswith(lower_tail[-k:]):
                        hold = k
                        break
                emit_len = len(self._buf) - hold
                if emit_len > 0:
                    out.append(("thinking", self._buf[:emit_len]))
                    self._buf = self._buf[emit_len:]
                break

        return out

    def flush(self) -> List[Tuple[str, str]]:
        if not self._buf:
            return []
        kind = "thinking" if self._in_think else "content"
        rem = self._buf
        self._buf = ""
        return [(kind, rem)]


# Ngưỡng tối đa ký tự Thinking cho model local để tránh tự lặp lòng vòng
MAX_THINKING_CHARS = 2800

_RETHINK_LOOP_RE = re.compile(
    r"(?:\bwait\b[,.:\s]|let me (?:re)?check|let's check again|khoan đã|kiểm tra lại lần nữa|xem lại tài liệu)",
    re.IGNORECASE,
)


def has_rethinking_loop(text: str) -> bool:
    """Phát hiện sớm trạng thái model nhỏ tự nghi ngờ / kiểm tra lại nhiều vòng trong Thinking."""
    if not text:
        return False
    return len(_RETHINK_LOOP_RE.findall(text)) >= 3


def find_loop_cut(text: str) -> Optional[int]:
    """
    Model nhỏ đôi khi lặp nguyên một khối hoặc một câu dài đến hết max_tokens.
    Trả về vị trí bắt đầu khối lặp (để cắt), hoặc None nếu không lặp.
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

    counts: Dict[str, int] = {}
    for i, key in enumerate(keys):
        counts[key] = counts.get(key, 0) + 1
        if counts[key] >= 3:
            return starts[i]
        if i >= 1 and i < len(keys) - 1:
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

    # Số lượt hội thoại (user+assistant) gần nhất được giữ lại
    MAX_HISTORY_TURNS = 7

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
        ollama_num_ctx: Optional[int] = None,
    ):
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self._timeout = timeout
        self._ollama_host = ollama_host or os.getenv("OLLAMA_HOST", "http://localhost:11434")
        self._ollama_model = ollama_model or os.getenv("OLLAMA_MODEL_NAME", "qwen3.5:4b")
        self._ollama_num_ctx = ollama_num_ctx or int(os.getenv("OLLAMA_NUM_CTX", "32768"))

        # ── Conversation history theo session_id (sliding window 7 lượt gần nhất) ──
        # Mỗi phần tử: {"role": "user"|"assistant", "content": str}
        self._sessions: Dict[str, List[Dict[str, str]]] = {}
        self._history: List[Dict[str, str]] = self._sessions.setdefault("default", [])

        # Luôn giữ OpenAI-compatible client cho LM Studio để user có thể chọn linh hoạt ở UI
        self.client = OpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=timeout,
        )

        # ── Chọn backend mặc định: ưu tiên DEFAULT_LLM_BACKEND (mặc định Ollama qwen3.5:4b) ──
        _gemini_key = gemini_api_key or os.getenv("GEMINI_API_KEY", "")
        _gemini_model = gemini_model or os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
        _default_backend = os.getenv("DEFAULT_LLM_BACKEND", "ollama").strip().lower()

        if _gemini_key and _GEMINI_AVAILABLE:
            self._gemini_client = genai.Client(api_key=_gemini_key)
            self._gemini_config = genai_types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=temperature,
                max_output_tokens=max_tokens,
            )
            self._gemini_model_name = _gemini_model
        else:
            if _gemini_key and not _GEMINI_AVAILABLE:
                logger.warning(
                    "GEMINI_API_KEY được set nhưng google-genai chưa cài. "
                    "Bỏ qua Gemini. Chạy: pip install google-genai"
                )
            self._gemini_client = None
            self._gemini_model_name = _gemini_model

        if _default_backend == "gemini" and self._gemini_client is not None:
            self._backend = "gemini"
            logger.info(
                f"LegalGenerator khởi tạo | default_backend=Gemini | model={_gemini_model} | "
                f"temperature={temperature} | max_output_tokens={max_tokens}"
            )
        elif _default_backend == "lmstudio":
            self._backend = "lmstudio"
            logger.info(
                f"LegalGenerator khởi tạo | default_backend=LMStudio | model={model} | "
                f"ollama_model={self._ollama_model} | base_url={base_url}"
            )
        else:
            self._backend = "ollama"
            logger.info(
                f"LegalGenerator khởi tạo | default_backend=Ollama | model={self._ollama_model} | "
                f"temperature={temperature} | max_output_tokens={max_tokens} | host={self._ollama_host}"
            )

    # ── Conversation History Management ──────────────────────────────────────

    def _get_session_history(self, session_id: Optional[str] = None) -> List[Dict[str, str]]:
        sid = (session_id or "default").strip() or "default"
        if sid == "default":
            return self._history
        return self._sessions.setdefault(sid, [])

    def _resolve_history(
        self,
        history: Optional[List[Dict[str, str]]] = None,
        session_id: Optional[str] = None,
    ) -> List[Dict[str, str]]:
        max_messages = self.MAX_HISTORY_TURNS * 2
        if history is not None:
            cleaned: List[Dict[str, str]] = []
            for item in history:
                role = (item.get("role") or "").strip().lower()
                content = (item.get("content") or "").strip()
                if role in ("user", "assistant") and content:
                    cleaned.append({"role": role, "content": content})
            return cleaned[-max_messages:]
        return list(self._get_session_history(session_id)[-max_messages:])

    def add_to_history(
        self,
        user_msg: str,
        assistant_msg: str,
        session_id: Optional[str] = None,
    ) -> None:
        """
        Thêm một lượt hội thoại vào history theo session_id.
        Giữ tối đa MAX_HISTORY_TURNS (7) lượt gần nhất (sliding window).
        """
        sid = (session_id or "default").strip() or "default"
        buf = self._get_session_history(sid)
        buf.append({"role": "user", "content": user_msg})
        buf.append({"role": "assistant", "content": assistant_msg})
        max_messages = self.MAX_HISTORY_TURNS * 2
        if len(buf) > max_messages:
            trimmed = buf[-max_messages:]
            if sid == "default":
                self._history = trimmed
                self._sessions["default"] = trimmed
            else:
                self._sessions[sid] = trimmed
            logger.debug(
                f"History trimmed ({sid}) → giữ {self.MAX_HISTORY_TURNS} lượt gần nhất "
                f"({max_messages} messages)"
            )

    def clear_history(self, session_id: Optional[str] = None) -> None:
        """Xóa lịch sử hội thoại (một session hoặc toàn bộ)."""
        if session_id:
            sid = session_id.strip()
            self._sessions.pop(sid, None)
            if sid == "default":
                self._history = self._sessions.setdefault("default", [])
        else:
            self._sessions.clear()
            self._history = self._sessions.setdefault("default", [])
        logger.info("Conversation history đã được xóa.")

    @property
    def history_turns(self) -> int:
        """Số lượt hội thoại hiện đang lưu trong history mặc định."""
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
        lang: Optional[str] = None,
    ) -> str:
        """Xây dựng user prompt từ RAG context và ngữ cảnh web/tool (nếu có)."""
        target_lang = lang or detect_query_language(query)
        context_str = self._build_context(chunks)
        if extra_system_context:
            context_str = f"{context_str}\n\n[THÔNG TIN TRA CỨU TRỰC TUYẾN]\n{extra_system_context}"
        template = CONTEXT_TEMPLATE_EN if target_lang == "en" else CONTEXT_TEMPLATE_VI
        return template.format(chunks=context_str, query=query)

    def _build_system_prompt(self, lang: str, thinking: bool = False, provider: str = "lmstudio") -> str:
        sys_prompt = SYSTEM_PROMPT
        if lang == "en":
            sys_prompt += (
                "\n\n## Mandatory Language Rule\n"
                "The user's question is in English. You MUST respond completely in English "
                "(preserving exact Vietnamese legal citations/article numbers from [CONTEXT])."
            )
            if thinking and provider == "ollama":
                sys_prompt += (
                    "\n\n## Thinking Rule (Strict)\n"
                    "- Think concisely in English in at most 4–6 short bullet points (under 250 words).\n"
                    "- DO NOT repeat 'Wait...', 'Let me recheck...', or re-evaluate the same document multiple times.\n"
                    "- If [CONTEXT] lacks the direct legal provision, note in 1 single bullet what [CONTEXT] covers vs. what is missing, then immediately write the final English answer."
                )
            elif thinking and provider == "lmstudio":
                sys_prompt += (
                    "\n\n## Thinking Mode\n"
                    "Write brief IRAC reasoning in English inside <think>...</think> tags "
                    "before outputting the final English answer."
                )
        else:
            sys_prompt += (
                "\n\n## Quy tắc ngôn ngữ bắt buộc\n"
                "Câu hỏi của người dùng là Tiếng Việt. BẮT BUỘC trả lời hoàn toàn bằng Tiếng Việt."
            )
            if thinking and provider == "ollama":
                sys_prompt += (
                    "\n\n## Quy tắc Thinking (Bắt buộc)\n"
                    "- Suy nghĩ ngắn gọn hoàn toàn bằng Tiếng Việt trong tối đa 4–6 gạch đầu dòng ngắn (dưới 250 từ).\n"
                    "- TUYỆT ĐỐI KHÔNG tự lặp lại 'Wait...', 'Khoan đã...', 'Kiểm tra lại...' hay đọc đi đọc lại cùng một văn bản nhiều lần.\n"
                    "- Nếu [CONTEXT] thiếu điều luật trực tiếp (hoặc chỉ có văn bản liên quan gián tiếp), kết luận ngay trong 1 gạch đầu dòng phần đã có và phần còn thiếu, rồi chuyển thẳng sang câu trả lời chính thức bằng Tiếng Việt."
                )
            elif thinking and provider == "lmstudio":
                sys_prompt += (
                    "\n\n## Chế độ Thinking\n"
                    "Hãy trình bày ngắn gọn bước suy luận IRAC bằng Tiếng Việt bên trong cặp thẻ <think>...</think> "
                    "trước khi viết câu trả lời chính thức bên ngoài."
                )
        return sys_prompt

    def _build_messages(
        self,
        query: str,
        chunks: List[Dict[str, Any]],
        include_history: bool = True,
        thinking: bool = False,
        extra_system_context: Optional[str] = None,
        provider: str = "lmstudio",
        history: Optional[List[Dict[str, str]]] = None,
        session_id: Optional[str] = None,
    ) -> List[Dict[str, str]]:
        """
        Xây dựng danh sách messages theo định dạng OpenAI / Ollama Chat.
        Chèn tối đa 7 lượt conversation history (nếu có) giữa system prompt và câu hỏi hiện tại.
        """
        lang = detect_query_language(query)
        user_content = self._build_user_prompt(
            query, chunks, extra_system_context=extra_system_context, lang=lang
        )
        sys_prompt = self._build_system_prompt(lang=lang, thinking=thinking, provider=provider)

        messages: List[Dict[str, str]] = [{"role": "system", "content": sys_prompt}]

        if include_history:
            resolved_history = self._resolve_history(history=history, session_id=session_id)
            if resolved_history:
                messages.extend(resolved_history)
                logger.debug(
                    f"Đã chèn {len(resolved_history) // 2} lượt hội thoại gần nhất vào messages ({provider})."
                )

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
            model = (llm_model or self._ollama_model or "qwen3.5:4b").strip()
            return "ollama", model
        if provider == "gemini" and self._gemini_client is not None:
            model = (llm_model or self._gemini_model_name).strip()
            return "gemini", model
        model = (llm_model or self.model).strip()
        return "lmstudio", model

    # ── Gemini Backend ────────────────────────────────────────────────────────

    def _build_gemini_contents(
        self,
        query: str,
        chunks: List[Dict[str, Any]],
        extra_system_context: Optional[str] = None,
        history: Optional[List[Dict[str, str]]] = None,
        session_id: Optional[str] = None,
    ) -> Tuple[Any, Any]:
        lang = detect_query_language(query)
        sys_prompt = self._build_system_prompt(lang=lang, thinking=False, provider="gemini")
        user_prompt = self._build_user_prompt(
            query, chunks, extra_system_context=extra_system_context, lang=lang
        )
        resolved_history = self._resolve_history(history=history, session_id=session_id)
        if resolved_history:
            hist_lines = []
            for m in resolved_history:
                speaker = "User" if m["role"] == "user" else "Assistant"
                hist_lines.append(f"{speaker}: {m['content']}")
            contents = "[CONVERSATION HISTORY]\n" + "\n".join(hist_lines) + "\n\n" + user_prompt
        else:
            contents = user_prompt
        cfg = genai_types.GenerateContentConfig(
            system_instruction=sys_prompt,
            temperature=self.temperature,
            max_output_tokens=self.max_tokens,
        )
        return contents, cfg

    def _generate_gemini(
        self,
        query: str,
        chunks: List[Dict[str, Any]],
        extra_system_context: Optional[str] = None,
        history: Optional[List[Dict[str, str]]] = None,
        session_id: Optional[str] = None,
    ) -> Optional[str]:
        """Sinh câu trả lời qua Gemini API (non-streaming)."""
        contents, cfg = self._build_gemini_contents(
            query, chunks, extra_system_context=extra_system_context, history=history, session_id=session_id
        )
        try:
            response = self._gemini_client.models.generate_content(
                model=self._gemini_model_name,
                contents=contents,
                config=cfg,
            )
            text = response.text.strip() if response.text else ""
            if not text:
                logger.warning("Gemini trả về response rỗng.")
                return None
            self.add_to_history(query, text, session_id=session_id)
            return text
        except Exception as e:
            logger.error(f"Gemini generate lỗi: {e}")
            return None

    def _generate_stream_gemini(
        self,
        query: str,
        chunks: List[Dict[str, Any]],
        extra_system_context: Optional[str] = None,
        history: Optional[List[Dict[str, str]]] = None,
        session_id: Optional[str] = None,
    ) -> Iterator[str]:
        """Sinh câu trả lời qua Gemini API (streaming)."""
        contents, cfg = self._build_gemini_contents(
            query, chunks, extra_system_context=extra_system_context, history=history, session_id=session_id
        )
        try:
            for chunk_resp in self._gemini_client.models.generate_content_stream(
                model=self._gemini_model_name,
                contents=contents,
                config=cfg,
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
        history: Optional[List[Dict[str, str]]] = None,
        session_id: Optional[str] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Stream từng sự kiện thinking/content từ Ollama Local LLM (qwen3:4b)."""
        if not _OLLAMA_AVAILABLE or ollama_sdk is None:
            logger.error("Thư viện ollama chưa được cài đặt. Chạy: pip install ollama")
            yield {"type": "done", "answer": None, "thinking": None, "provider": "ollama", "model": model}
            return

        def _run_ollama_pass(use_thinking: bool) -> Iterator[Dict[str, Any]]:
            messages = self._build_messages(
                query,
                chunks,
                include_history=True,
                thinking=use_thinking,
                extra_system_context=extra_system_context,
                provider="ollama",
                history=history,
                session_id=session_id,
            )
            # Qwen3 Thinking dễ bị lặp nếu temperature quá thấp (0.1); chuẩn khuyến nghị >= 0.6 + repeat_penalty
            token_budget = max(self.max_tokens, 4096) if use_thinking else self.max_tokens
            options = {
                "temperature": max(self.temperature, 0.6) if use_thinking else max(self.temperature, 0.25),
                "top_p": 0.95 if use_thinking else 0.9,
                "repeat_penalty": 1.1,
                "num_predict": token_budget,
                "num_ctx": self._ollama_num_ctx,
            }

            client = ollama_sdk.Client(host=self._ollama_host)
            try:
                stream = client.chat(
                    model=model,
                    messages=messages,
                    stream=True,
                    think=use_thinking,
                    options=options,
                )
            except TypeError:
                stream = client.chat(
                    model=model,
                    messages=messages,
                    stream=True,
                    options=options,
                )

            splitter = ThinkStreamSplitter()
            thinking_parts: List[str] = []
            content = ""
            think_aborted = False

            for event in stream:
                msg = getattr(event, "message", None) or (event.get("message") if isinstance(event, dict) else None)
                if not msg:
                    continue
                t_piece = getattr(msg, "thinking", None) if not isinstance(msg, dict) else msg.get("thinking")
                if t_piece:
                    thinking_parts.append(t_piece)
                    if use_thinking:
                        yield {"type": "thinking", "delta": t_piece}
                    think_so_far = "".join(thinking_parts)
                    if (
                        len(think_so_far) > MAX_THINKING_CHARS
                        or has_rethinking_loop(think_so_far)
                        or ("\n" in t_piece and find_loop_cut(think_so_far) is not None)
                    ):
                        logger.warning(f"Ollama ({model}): Thinking quá dài hoặc tự lặp → dừng Thinking và chuyển sang trả lời trực tiếp.")
                        think_aborted = True
                        break

                c_piece = getattr(msg, "content", None) if not isinstance(msg, dict) else msg.get("content")
                if c_piece:
                    for kind, delta_text in splitter.feed(c_piece):
                        if kind == "thinking":
                            thinking_parts.append(delta_text)
                            if use_thinking:
                                yield {"type": "thinking", "delta": delta_text}
                        else:
                            content += delta_text
                            yield {"type": "content", "delta": delta_text}
                            if "\n" in delta_text:
                                cut = find_loop_cut(content)
                                if cut is not None:
                                    logger.warning(f"Ollama: phát hiện lặp khối ở ký tự {cut} → dừng sinh và cắt.")
                                    content = content[:cut]
                                    break
                    else:
                        continue
                    break

            for kind, rem in splitter.flush():
                if kind == "thinking":
                    thinking_parts.append(rem)
                    if use_thinking:
                        yield {"type": "thinking", "delta": rem}
                else:
                    content += rem
                    yield {"type": "content", "delta": rem}

            cut = find_loop_cut(content)
            if cut is not None:
                content = content[:cut]

            inline_think, clean_answer = split_thinking_tags(content)
            combined_think = "".join(thinking_parts).strip() or inline_think
            if think_aborted:
                clean_answer = ""
            yield {
                "type": "_internal_result",
                "answer": clean_answer,
                "thinking": combined_think if use_thinking else None,
            }

        try:
            final_answer = ""
            final_thinking: Optional[str] = None
            for ev in _run_ollama_pass(thinking):
                if ev["type"] == "_internal_result":
                    final_answer = ev["answer"]
                    final_thinking = ev["thinking"]
                else:
                    yield ev

            # Nếu Thinking dùng hết token hoặc bị lặp khiến content rỗng → tự động fallback sang think=False
            if not final_answer and thinking:
                logger.info(f"Ollama ({model}): không có content sau Thinking → tự động chạy lại với think=False.")
                for ev in _run_ollama_pass(False):
                    if ev["type"] == "_internal_result":
                        final_answer = ev["answer"]
                    else:
                        yield ev

            if not final_answer:
                logger.warning("Generator (Ollama): trả về content rỗng.")
                yield {
                    "type": "done",
                    "answer": None,
                    "thinking": final_thinking if thinking else None,
                    "provider": "ollama",
                    "model": model,
                }
                return

            self.add_to_history(query, final_answer, session_id=session_id)
            logger.info(
                f"Stage 5 done (Ollama/{model}) | answer_len={len(final_answer)} chars | "
                f"thinking={'yes' if final_thinking else 'no'} | num_ctx={self._ollama_num_ctx} | "
                f"history={len(self._get_session_history(session_id)) // 2}/{self.MAX_HISTORY_TURNS}"
            )
            yield {
                "type": "done",
                "answer": final_answer,
                "thinking": final_thinking if thinking else None,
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
        history: Optional[List[Dict[str, str]]] = None,
        session_id: Optional[str] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Stream từng sự kiện content từ LM Studio OpenAI-compatible API."""
        messages = self._build_messages(
            query,
            chunks,
            include_history=True,
            thinking=thinking,
            extra_system_context=extra_system_context,
            provider="lmstudio",
            history=history,
            session_id=session_id,
        )
        token_budget = max(self.max_tokens, 3072) if thinking else self.max_tokens
        try:
            stream = self.client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=max(self.temperature, 0.2),
                max_tokens=token_budget,
                frequency_penalty=0.15,
                stream=True,
            )

            splitter = ThinkStreamSplitter()
            thinking_parts: List[str] = []
            content = ""
            for chunk_event in stream:
                delta = chunk_event.choices[0].delta if chunk_event.choices else None
                if not delta:
                    continue
                reasoning_piece = getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None)
                if reasoning_piece:
                    thinking_parts.append(reasoning_piece)
                    if thinking:
                        yield {"type": "thinking", "delta": reasoning_piece}
                if not delta.content:
                    continue

                for kind, delta_text in splitter.feed(delta.content):
                    if kind == "thinking":
                        thinking_parts.append(delta_text)
                        if thinking:
                            yield {"type": "thinking", "delta": delta_text}
                    else:
                        content += delta_text
                        yield {"type": "content", "delta": delta_text}
                        if "\n" in delta_text:
                            cut = find_loop_cut(content)
                            if cut is not None:
                                logger.warning(f"Generator: phát hiện lặp khối ở ký tự {cut} → dừng sinh và cắt.")
                                content = content[:cut]
                                stream.close()
                                break
                else:
                    continue
                break

            for kind, rem in splitter.flush():
                if kind == "thinking":
                    thinking_parts.append(rem)
                    if thinking:
                        yield {"type": "thinking", "delta": rem}
                else:
                    content += rem
                    yield {"type": "content", "delta": rem}

            cut = find_loop_cut(content)
            if cut is not None:
                content = content[:cut]

            inline_think, clean_answer = split_thinking_tags(content)
            combined_think = "".join(thinking_parts).strip() or inline_think
            if not clean_answer:
                logger.warning("Generator: LLM trả về content rỗng.")
                yield {
                    "type": "done",
                    "answer": None,
                    "thinking": combined_think if thinking else None,
                    "provider": "lmstudio",
                    "model": model,
                }
                return

            self.add_to_history(query, clean_answer, session_id=session_id)
            logger.info(
                f"Stage 5 done (LMStudio/{model}) | answer_len={len(clean_answer)} chars | "
                f"history={len(self._get_session_history(session_id)) // 2}/{self.MAX_HISTORY_TURNS} turns"
            )
            yield {
                "type": "done",
                "answer": clean_answer,
                "thinking": combined_think if thinking else None,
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
        history: Optional[List[Dict[str, str]]] = None,
        session_id: Optional[str] = None,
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
            for delta in self._generate_stream_gemini(
                query,
                chunks,
                extra_system_context=extra_system_context,
                history=history,
                session_id=session_id,
            ):
                parts.append(delta)
                yield {"type": "content", "delta": delta}
            answer = "".join(parts).strip() or None
            if answer:
                self.add_to_history(query, answer, session_id=session_id)
            yield {"type": "done", "answer": answer, "thinking": None, "provider": provider, "model": target_model}
            return

        if provider == "ollama":
            yield from self._iter_ollama_events(
                query=query,
                chunks=chunks,
                model=target_model,
                thinking=thinking,
                extra_system_context=extra_system_context,
                history=history,
                session_id=session_id,
            )
            return

        yield from self._iter_lmstudio_events(
            query=query,
            chunks=chunks,
            model=target_model,
            thinking=thinking,
            extra_system_context=extra_system_context,
            history=history,
            session_id=session_id,
        )

    def generate_detailed(
        self,
        query: str,
        chunks: List[Dict[str, Any]],
        llm_provider: Optional[str] = None,
        llm_model: Optional[str] = None,
        thinking: bool = False,
        extra_system_context: Optional[str] = None,
        history: Optional[List[Dict[str, str]]] = None,
        session_id: Optional[str] = None,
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
            history=history,
            session_id=session_id,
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
        history: Optional[List[Dict[str, str]]] = None,
        session_id: Optional[str] = None,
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
            history=history,
            session_id=session_id,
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
        history: Optional[List[Dict[str, str]]] = None,
        session_id: Optional[str] = None,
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
            history=history,
            session_id=session_id,
        ):
            if ev.get("type") == "content" and ev.get("delta"):
                yield ev["delta"]

