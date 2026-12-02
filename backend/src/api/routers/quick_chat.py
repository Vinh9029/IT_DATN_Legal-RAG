"""
Trợ lý Hỏi Đáp Nhanh (Pop-up Chatbot cho Trang chủ & Thư viện Pháp luật).

Thiết kế nhẹ, KHÔNG gọi RAG pipeline (không tải Qdrant/BM25/Reranker vào RAM):
- Sử dụng System Prompt pháp lý Việt Nam chuẩn mực + ngữ cảnh Điều luật/Văn bản
  do người dùng đang đọc (truyền từ Law_reader/Library) để giải thích nhanh, chính xác.
- Hỗ trợ cả LM Studio (Qwen 2.5B Instruct) và Ollama Local (qwen3:4b + Thinking streaming).
"""

from __future__ import annotations

import json
import queue
import threading
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from loguru import logger
from openai import APIConnectionError, APIError, APITimeoutError, OpenAI
from pydantic import BaseModel, Field

from config.settings import (
    ANSWER_TEMPERATURE,
    LLM_API_KEY,
    LLM_BASE_URL,
    LLM_MODEL_NAME,
    MAX_TOKENS,
    OLLAMA_HOST,
    OLLAMA_MODEL_NAME,
)
from src.retrieval.generator import split_thinking_tags

try:
    import ollama as ollama_sdk
    _OLLAMA_AVAILABLE = True
except ImportError:
    ollama_sdk = None
    _OLLAMA_AVAILABLE = False

router = APIRouter()

QUICK_SYSTEM_PROMPT = """Bạn là Trợ lý Pháp lý Nhanh của nền tảng LƯU HÀNH — chuyên giải đáp pháp luật Việt Nam rõ ràng, súc tích và chuẩn xác.

## Nguyên tắc trả lời
1. **Ngôn ngữ & Cấu trúc**: Trả lời bằng tiếng Việt tự nhiên, dễ hiểu với người không chuyên; dùng gạch đầu dòng hoặc đánh số khi liệt kê điều kiện, hệ quả hoặc các bước thực hiện.
2. **Tuân thủ ngữ cảnh (nếu người dùng đang đọc Điều luật / Văn bản)**:
   - Nếu có `[NGỮ CẢNH VĂN BẢN / ĐIỀU LUẬT]`, hãy bám sát nội dung điều luật đó để giải thích ý nghĩa, đối tượng áp dụng, ngoại lệ và ví dụ minh họa thực tế.
   - Không bịa đặt số hiệu điều luật, mức phạt hay thời hiệu khi bạn không chắc chắn.
3. **Trung thực & Giới hạn**: Nếu câu hỏi đòi hỏi đối chiếu nhiều văn bản ngoài ngữ cảnh hiện tại hoặc tình huống tranh chấp phức tạp, hãy trả lời định hướng cơ bản và gợi ý người dùng mở trang **Trợ lý AI chính thức (/tro-ly)** để tra cứu sâu qua hệ thống Hybrid RAG.
4. **Độ dài hợp lý**: Ngắn gọn, đi thẳng vào trọng tâm (khoảng 120–300 từ), phù hợp đọc trong cửa sổ pop-up."""

_client: Optional[OpenAI] = None


def _get_lmstudio_client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(base_url=LLM_BASE_URL, api_key=LLM_API_KEY, timeout=90.0, max_retries=0)
    return _client


class QuickChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class QuickChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=3000)
    history: List[QuickChatTurn] = Field(default=[], max_length=20)
    mode: Literal["home", "library"] = "home"
    context_label: Optional[str] = Field(None, max_length=250)
    context_text: Optional[str] = Field(None, max_length=4000)
    llm_provider: Optional[Literal["lmstudio", "ollama"]] = None
    llm_model: Optional[str] = Field(None, max_length=120)
    thinking: bool = False


def _resolve_backend(provider: Optional[str], model: Optional[str]) -> tuple[str, str]:
    p = (provider or "lmstudio").strip().lower()
    if p == "ollama":
        return "ollama", (model or OLLAMA_MODEL_NAME).strip()
    return "lmstudio", (model or LLM_MODEL_NAME).strip()


def _build_messages(req: QuickChatRequest) -> List[Dict[str, str]]:
    messages: List[Dict[str, str]] = [{"role": "system", "content": QUICK_SYSTEM_PROMPT}]
    if req.context_label or req.context_text:
        ctx_parts = []
        if req.context_label:
            ctx_parts.append(f"Văn bản / Điều luật đang xem: {req.context_label}")
        if req.context_text:
            ctx_parts.append(f"Nội dung trích:\n{req.context_text.strip()}")
        messages.append({"role": "system", "content": "[NGỮ CẢNH VĂN BẢN / ĐIỀU LUẬT]\n" + "\n".join(ctx_parts)})

    for turn in req.history[-8:]:
        messages.append({"role": turn.role, "content": turn.content})

    messages.append({"role": "user", "content": req.message.strip()})
    return messages


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post("/quick-chat/stream")
def quick_chat_stream(req: QuickChatRequest):
    """Stream phản hồi LLM dựa trên System Prompt chuẩn (không chạy RAG)."""
    provider, target_model = _resolve_backend(req.llm_provider, req.llm_model)
    messages = _build_messages(req)
    token_budget = max(MAX_TOKENS, 2560) if req.thinking else min(MAX_TOKENS, 1200)

    def event_stream():
        q: "queue.Queue[Optional[dict]]" = queue.Queue()

        def worker():
            try:
                if provider == "ollama":
                    if not _OLLAMA_AVAILABLE or ollama_sdk is None:
                        q.put({"type": "error", "detail": "Thư viện ollama chưa được cài đặt ở backend."})
                        return
                    client = ollama_sdk.Client(host=OLLAMA_HOST, timeout=90.0)
                    options = {"temperature": ANSWER_TEMPERATURE, "num_predict": token_budget}
                    try:
                        stream = client.chat(
                            model=target_model,
                            messages=messages,
                            stream=True,
                            think=req.thinking,
                            options=options,
                        )
                    except TypeError:
                        stream = client.chat(
                            model=target_model,
                            messages=messages,
                            stream=True,
                            options=options,
                        )

                    thinking_parts: List[str] = []
                    content_parts: List[str] = []
                    for ev in stream:
                        msg = getattr(ev, "message", None) or (ev.get("message") if isinstance(ev, dict) else None)
                        if not msg:
                            continue
                        t_piece = getattr(msg, "thinking", None) if not isinstance(msg, dict) else msg.get("thinking")
                        if t_piece:
                            thinking_parts.append(t_piece)
                            if req.thinking:
                                q.put({"type": "thinking", "delta": t_piece})
                        c_piece = getattr(msg, "content", None) if not isinstance(msg, dict) else msg.get("content")
                        if c_piece:
                            content_parts.append(c_piece)
                            q.put({"type": "content", "delta": c_piece})

                    raw = "".join(content_parts).strip()
                    inline_think, clean_answer = split_thinking_tags(raw)
                    final_think = "".join(thinking_parts).strip() or inline_think
                    q.put({
                        "type": "done",
                        "answer": clean_answer,
                        "thinking_content": final_think if req.thinking else None,
                        "model_used": f"ollama/{target_model}",
                    })
                    return

                # LM Studio / OpenAI-compatible
                client = _get_lmstudio_client()
                stream = client.chat.completions.create(
                    model=target_model,
                    messages=messages,
                    temperature=ANSWER_TEMPERATURE,
                    max_tokens=token_budget,
                    stream=True,
                )
                content_parts = []
                for chunk in stream:
                    delta = chunk.choices[0].delta if chunk.choices else None
                    if delta and delta.content:
                        content_parts.append(delta.content)
                        q.put({"type": "content", "delta": delta.content})

                raw = "".join(content_parts).strip()
                think_block, clean_answer = split_thinking_tags(raw)
                q.put({
                    "type": "done",
                    "answer": clean_answer,
                    "thinking_content": think_block if req.thinking else None,
                    "model_used": f"lmstudio/{target_model}",
                })
            except (APIConnectionError, APITimeoutError) as e:
                logger.warning(f"QuickChat không kết nối được {provider}: {e}")
                q.put({"type": "error", "detail": f"Chưa kết nối được {provider} ({target_model})."})
            except APIError as e:
                q.put({"type": "error", "detail": f"LLM lỗi: {e.message}"})
            except Exception as e:
                logger.error(f"QuickChat ({provider}/{target_model}) lỗi: {e}")
                q.put({"type": "error", "detail": f"Lỗi xử lý {provider}: {e}"})
            finally:
                q.put(None)

        threading.Thread(target=worker, daemon=True).start()
        while True:
            item = q.get()
            if item is None:
                break
            yield _sse(item)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
