"""
Stage 1: User Prompt Rewriting + PhoBERT Specificity Classification.

Thay thế hoàn toàn bước "evolve prompt" trước đây:
1. Dùng model PhoBERT đã fine-tuned (`RoutingClassifier`) trực tiếp trên
   **User Input** gốc để phân loại độ đặc thù: ``broad`` | ``narrow``.
2. Chuẩn hóa & viết lại câu hỏi của người dùng (`rewrite`) để tăng độ khớp
   khi truy xuất Hybrid Search (Dense + BM25) mà KHÔNG làm thay đổi ý định
   hay mở rộng (evolve) sang câu hỏi khác.
"""

import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, Optional

from loguru import logger
from openai import OpenAI

from evol_instruct.src.qa_specificity.routing_classifier import RoutingClassifier

try:
    import ollama as ollama_sdk
    _OLLAMA_AVAILABLE = True
except ImportError:
    ollama_sdk = None
    _OLLAMA_AVAILABLE = False

try:
    from google import genai
    from google.genai import types as genai_types
    _GEMINI_AVAILABLE = True
except ImportError:
    _GEMINI_AVAILABLE = False


USER_REWRITE_PROMPT_VI = """Bạn là chuyên gia pháp lý Việt Nam. Hãy viết lại câu hỏi của người dùng cho rõ ràng, chuẩn thuật ngữ pháp luật để phục vụ tìm kiếm văn bản, KHÔNG thay đổi ý định và KHÔNG mở rộng phạm vi câu hỏi.

Câu hỏi gốc: {query}

Quy tắc bắt buộc:
1. Chuẩn hóa từ ngữ đời thường sang thuật ngữ pháp lý Việt Nam (vd: "bị bắt" → "bị tạm giữ/tạm giam", "xin ly hôn" → "yêu cầu giải quyết ly hôn", "hoãn quân sự" → "tạm hoãn gọi nhập ngũ").
2. Giữ nguyên ngôn ngữ Tiếng Việt và toàn bộ ý định/chủ thể của câu hỏi gốc.
3. Chỉ trả về đúng 1 câu hỏi đã viết lại, không giải thích, không thêm câu hỏi phụ."""

USER_REWRITE_PROMPT_EN = """You are a Vietnamese legal expert. Rewrite the user's question clearly with accurate legal terminology for document retrieval, WITHOUT changing the user's intent or expanding the scope.

Original question: {query}

Strict rules:
1. Clarify colloquial phrasing into standard legal terminology while preserving the exact intent.
2. Keep the output in English.
3. Return ONLY the single rewritten question, with no explanation."""

_VI_DIACRITICS_RE = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ"
    r"ÀÁẠẢÃÂẦẤẬẨẪĂẰẮẶẲẴÈÉẸẺẼÊỀẾỆỂỄÌÍỊỈĨÒÓỌỎÕÔỒỐỘỔỖƠỜỚỢỞỠÙÚỤỦŨƯỪỨỰỬỮỲÝỴỶỸĐ]"
)


class QueryRewriter:
    """
    Stage 1: Phân loại câu hỏi (PhoBERT RoutingClassifier trên User Input)
    kết hợp chuẩn hóa & viết lại câu hỏi (rule-based + optional LLM rewrite).
    """

    _LLM_REWRITE_MIN_CHARS = 25

    _LEGAL_TERM_MAP = {
        "miễn nghĩa vụ quân sự": "miễn nghĩa vụ quân sự hoặc tạm hoãn gọi nhập ngũ",
        "hoãn quân sự": "tạm hoãn gọi nhập ngũ",
        "hoãn nghĩa vụ": "tạm hoãn gọi nhập ngũ",
        "nhập ngũ trễ": "tạm hoãn gọi nhập ngũ",
        "đi bộ đội": "thực hiện nghĩa vụ quân sự",
        "bị bắt": "bị tạm giữ hình sự",
        "xin ly hôn": "yêu cầu giải quyết ly hôn",
        "đất đai tranh chấp": "tranh chấp quyền sử dụng đất",
        "sang tên sổ đỏ": "chuyển nhượng đăng ký biến động quyền sử dụng đất",
        "sổ đỏ": "giấy chứng nhận quyền sử dụng đất",
        "sổ hồng": "giấy chứng nhận quyền sử dụng đất quyền sở hữu nhà ở",
        "bằng lái xe": "giấy phép lái xe",
        "bằng lái": "giấy phép lái xe",
        "thuế trốn": "trốn thuế",
        "lương không trả": "nợ lương người lao động",
        "đuổi việc": "chấm dứt hợp đồng lao động",
        "sa thải": "xử lý kỷ luật sa thải",
        "tăng ca": "làm thêm giờ",
        "thai sản": "chế độ thai sản bảo hiểm xã hội",
        "tai nạn lao động": "tai nạn lao động theo Luật An toàn vệ sinh lao động",
    }

    _EXPLICIT_CITATION_RE = re.compile(
        r"(?:điều\s*\d+|khoản\s*\d+|luật\s+\S+|bộ\s+luật|nghị\s*định|thông\s*tư|quyết\s*định|"
        r"\d{2,}/\d{4}/(?:qh|nđ|tt|qđ)|article\s*\d+|clause\s*\d+)",
        re.IGNORECASE,
    )

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        temperature: float = 0.2,
        model_dir: Optional[str | Path] = None,
        ollama_host: Optional[str] = None,
        ollama_model: Optional[str] = None,
        gemini_api_key: Optional[str] = None,
        gemini_model: Optional[str] = None,
    ):
        self.client = OpenAI(base_url=base_url, api_key=api_key, timeout=15.0, max_retries=0)
        self.model = model
        self.temperature = temperature
        self._ollama_host = ollama_host or os.getenv("OLLAMA_HOST", "http://localhost:11434")
        self._ollama_model = ollama_model or os.getenv("OLLAMA_MODEL_NAME", "qwen3.5:4b")
        self._gemini_model = gemini_model or os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

        gemini_key = gemini_api_key or os.getenv("GEMINI_API_KEY", "")
        self._gemini_client = (
            genai.Client(api_key=gemini_key) if (gemini_key and _GEMINI_AVAILABLE) else None
        )

        if model_dir is None:
            model_dir = Path(__file__).resolve().parents[2] / "models" / "routing_classifier"
        self.classifier = RoutingClassifier(model_dir=model_dir)

    def _rule_normalize(self, query: str) -> str:
        """Chuẩn hóa thuật ngữ đời thường → thuật ngữ pháp lý (giữ nguyên cấu trúc)."""
        result = query
        for informal, legal in self._LEGAL_TERM_MAP.items():
            pattern = re.compile(re.escape(informal), flags=re.IGNORECASE)
            if pattern.search(result):
                result = pattern.sub(legal, result)
                logger.debug(f"Rule normalize: '{informal}' → '{legal}'")
        return result

    def _needs_llm_rewrite(self, query: str) -> bool:
        """
        Gọi LLM rewrite cho câu hỏi đời thường / chưa nêu rõ điều luật cụ thể,
        chỉ bỏ qua khi câu hỏi đã trích dẫn rõ văn bản/điều khoản.
        """
        stripped = query.strip()
        if len(stripped) < self._LLM_REWRITE_MIN_CHARS:
            return True
        if self._EXPLICIT_CITATION_RE.search(stripped):
            return False
        # Nếu đã có >= 2 thuật ngữ pháp lý chuẩn và đủ dài thì không cần LLM rewrite
        formal_terms = [
            "tạm hoãn gọi nhập ngũ", "chấm dứt hợp đồng lao động", "tranh chấp quyền sử dụng đất",
            "giấy chứng nhận quyền sử dụng đất", "xử lý kỷ luật", "xử phạt vi phạm hành chính",
            "bồi thường thiệt hại", "tạm giữ hình sự", "khởi kiện",
        ]
        q_lower = stripped.lower()
        return not any(term in q_lower for term in formal_terms)

    def _is_english(self, query: str) -> bool:
        if _VI_DIACRITICS_RE.search(query):
            return False
        ascii_words = re.findall(r"[a-zA-Z]+", query)
        return len(ascii_words) >= 2

    def _llm_rewrite(
        self,
        query: str,
        llm_provider: Optional[str] = None,
        llm_model: Optional[str] = None,
    ) -> str:
        """Viết lại câu hỏi bằng LLM đang chọn; fallback an toàn về query đã chuẩn hóa."""
        prompt_tpl = USER_REWRITE_PROMPT_EN if self._is_english(query) else USER_REWRITE_PROMPT_VI
        prompt = prompt_tpl.format(query=query)
        provider = (llm_provider or os.getenv("DEFAULT_LLM_BACKEND", "ollama")).strip().lower()

        try:
            if provider == "ollama" and _OLLAMA_AVAILABLE and ollama_sdk is not None:
                client = ollama_sdk.Client(host=self._ollama_host, timeout=15.0)
                target_model = (llm_model or self._ollama_model).strip()
                resp = client.chat(
                    model=target_model,
                    messages=[{"role": "user", "content": prompt}],
                    think=False,
                    options={"temperature": self.temperature, "num_predict": 160},
                )
                msg = getattr(resp, "message", None) or (resp.get("message") if isinstance(resp, dict) else None)
                content = (getattr(msg, "content", None) if not isinstance(msg, dict) else msg.get("content")) or ""
                cleaned = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL | re.IGNORECASE).strip()
                return cleaned or query

            if provider == "gemini" and self._gemini_client is not None:
                resp = self._gemini_client.models.generate_content(
                    model=(llm_model or self._gemini_model).strip(),
                    contents=prompt,
                    config=genai_types.GenerateContentConfig(
                        temperature=self.temperature,
                        max_output_tokens=160,
                    ),
                )
                cleaned = (resp.text or "").strip()
                return cleaned or query

            response = self.client.chat.completions.create(
                model=(llm_model or self.model).strip(),
                messages=[{"role": "user", "content": prompt}],
                temperature=self.temperature,
                max_tokens=160,
            )
            choice = response.choices[0] if response.choices else None
            content = choice.message.content if choice else None
            return content.strip() if content and content.strip() else query
        except Exception as e:
            logger.warning(f"LLM rewrite skipped ({provider}), using normalized query: {e}")
            return query

    def rewrite(
        self,
        query: str,
        llm_provider: Optional[str] = None,
        llm_model: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Stage 1:
          1. Phân loại User Input bằng PhoBERT RoutingClassifier → 'broad' | 'narrow'
          2. Chuẩn hóa rule-based + viết lại câu hỏi (nếu cần) cho bước Retrieval
        """
        normalized = self._rule_normalize(query)
        if self._needs_llm_rewrite(normalized):
            # Chạy song song PhoBERT classifier và LLM rewrite vì cả hai đều chỉ phụ thuộc query gốc
            with ThreadPoolExecutor(max_workers=2) as pool:
                cls_future = pool.submit(self.classifier.predict, query)
                llm_future = pool.submit(
                    self._llm_rewrite,
                    normalized,
                    llm_provider=llm_provider,
                    llm_model=llm_model,
                )
                specificity = cls_future.result()
                rewritten_query = llm_future.result()
            rewrite_mode = "llm" if rewritten_query != normalized else "rule"
        else:
            specificity = self.classifier.predict(query)
            rewritten_query = normalized
            rewrite_mode = "rule"

        logger.info(
            f"Stage 1 | classifier={self.classifier.mode} ({specificity}) | "
            f"rewrite={rewrite_mode} | '{query}' → '{rewritten_query}'"
        )
        return {
            "rewritten_query": rewritten_query,
            "original_query": query,
            "rewrite_mode": rewrite_mode,
            "specificity": specificity,
            "classifier_mode": self.classifier.mode,
        }
