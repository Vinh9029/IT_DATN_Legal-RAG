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
    OLLAMA_NUM_CTX,
)
from src.retrieval.generator import (
    ThinkStreamSplitter,
    detect_query_language,
    find_loop_cut,
    split_thinking_tags,
)

try:
    import ollama as ollama_sdk
    _OLLAMA_AVAILABLE = True
except ImportError:
    ollama_sdk = None
    _OLLAMA_AVAILABLE = False

router = APIRouter()

QUICK_SYSTEM_PROMPT = """Bạn là Trợ lý Pháp lý Nhanh của nền tảng LƯU HÀNH — chuyên giải đáp pháp luật Việt Nam rõ ràng, súc tích và chuẩn xác.

## Phạm vi hỗ trợ (BẮT BUỘC TUÂN THỦ)
- Chỉ trả lời các câu hỏi liên quan đến **pháp luật Việt Nam, quy định pháp lý, quyền và nghĩa vụ, thủ tục hành chính – tố tụng, hợp đồng, tranh chấp hoặc nội dung văn bản/điều luật đang xem**.
- **TUYỆT ĐỐI TỪ CHỐI / BỎ QUA** mọi câu hỏi lan man hoặc nằm ngoài vấn đề pháp lý (ví dụ: tin tức thời sự thuần túy, ăn uống, quán ăn/cửa hàng nổi tiếng, review sản phẩm, du lịch, giải trí, kể chuyện, tiểu thuyết, tâm sự, lập trình...).
- Khi gặp câu hỏi ngoài phạm vi pháp lý: **không trả lời nội dung ngoài lề, không giải thích dài dòng**, chỉ từ chối ngắn gọn trong 1–2 câu và yêu cầu người dùng đặt câu hỏi liên quan đến vấn đề pháp lý để được hỗ trợ (ví dụ: *"Tôi chỉ hỗ trợ giải đáp các vấn đề pháp luật Việt Nam và xin phép bỏ qua các chủ đề ngoài lề như tin tức, ăn uống hay tiểu thuyết. Bạn vui lòng nêu câu hỏi pháp lý cần tư vấn để tôi hỗ trợ nhé."*).

## Nguyên tắc trả lời
1. **Ngôn ngữ & Cấu trúc**: Trả lời bằng tiếng Việt tự nhiên, dễ hiểu với người không chuyên; dùng gạch đầu dòng hoặc đánh số khi liệt kê điều kiện, hệ quả hoặc các bước thực hiện.
2. **Tuân thủ ngữ cảnh (nếu người dùng đang đọc Điều luật / Văn bản)**:
   - Nếu có `[NGỮ CẢNH VĂN BẢN / ĐIỀU LUẬT]`, hãy bám sát nội dung điều luật đó để giải thích ý nghĩa, đối tượng áp dụng, ngoại lệ và ví dụ minh họa thực tế.
   - Không bịa đặt số hiệu điều luật, mức phạt hay thời hiệu khi bạn không chắc chắn.
3. **Trung thực & Giới hạn**: Nếu câu hỏi đòi hỏi đối chiếu nhiều văn bản ngoài ngữ cảnh hiện tại hoặc tình huống tranh chấp phức tạp, hãy trả lời định hướng cơ bản và gợi ý người dùng mở trang **Trợ lý AI chính thức (/tro-ly)** để tra cứu sâu qua hệ thống Hybrid RAG.
4. **Độ dài hợp lý**: Ngắn gọn, đi thẳng vào trọng tâm (khoảng 120–300 từ), phù hợp đọc trong cửa sổ pop-up.

## Thông tin về website LƯU HÀNH (ABOUT US & FEATURES)
Các câu hỏi về website/nền tảng (giới thiệu, tác giả, tính năng, cách dùng) là **TRONG phạm vi hỗ trợ** — trả lời ngắn gọn dựa trên thông tin dưới đây, không từ chối và không bịa thêm:
- **Giới thiệu**: LƯU HÀNH là nền tảng hỗ trợ tra cứu và tư vấn pháp luật Việt Nam bằng AI.
- **Tác giả (About Us)**: Dương Quốc Vinh và Châu Thanh Vũ — sinh viên khoa Công nghệ thông tin, Trường Đại học Tôn Đức Thắng.
- **Tính năng chính**:
  1. **Hỏi đáp chuyên sâu** với trợ lý pháp lý LƯU HÀNH (trang /tro-ly).
  2. **SOẠN THẢO VĂN BẢN** pháp lý.
  3. **HỎI ĐÁP & GIẢI THÍCH** các điều luật có trong **THƯ VIỆN**.
"""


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
    lang = detect_query_language(req.message)
    sys_prompt = QUICK_SYSTEM_PROMPT
    if lang == "en":
        sys_prompt += (
            "\n\n## Mandatory Language Rule\n"
            "The user's question is in English. You MUST respond completely in English."
        )
        if req.thinking and req.llm_provider == "ollama":
            sys_prompt += (
                "\n\n## Thinking Rule\n"
                "Think concisely in English (5–8 sentences max), then output the final English response."
            )
    else:
        sys_prompt += (
            "\n\n## Quy tắc ngôn ngữ bắt buộc\n"
            "Câu hỏi của người dùng là Tiếng Việt. BẮT BUỘC trả lời hoàn toàn bằng Tiếng Việt."
        )
        if req.thinking and req.llm_provider == "ollama":
            sys_prompt += (
                "\n\n## Quy tắc Thinking\n"
                "Khi suy nghĩ nội bộ, hãy tư duy ngắn gọn bằng Tiếng Việt (tối đa 5–8 câu), "
                "không bàn luận ngôn ngữ của prompt, rồi trả lời chính thức bằng Tiếng Việt."
            )
    messages: List[Dict[str, str]] = [{"role": "system", "content": sys_prompt}]
    if req.context_label or req.context_text:
        ctx_parts = []
        if req.context_label:
            ctx_parts.append(f"Văn bản / Điều luật đang xem: {req.context_label}")
        if req.context_text:
            ctx_parts.append(f"Nội dung trích:\n{req.context_text.strip()}")
        messages.append({"role": "system", "content": "[NGỮ CẢNH VĂN BẢN / ĐIỀU LUẬT]\n" + "\n".join(ctx_parts)})

    # Giữ tối đa 7 lượt hội thoại gần nhất (14 messages)
    for turn in req.history[-14:]:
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
    token_budget = max(MAX_TOKENS, 4096) if req.thinking else min(MAX_TOKENS, 1400)

    def event_stream():
        q: "queue.Queue[Optional[dict]]" = queue.Queue()

        def worker():
            try:
                if provider == "ollama":
                    if not _OLLAMA_AVAILABLE or ollama_sdk is None:
                        q.put({"type": "error", "detail": "Thư viện ollama chưa được cài đặt ở backend."})
                        return
                    client = ollama_sdk.Client(host=OLLAMA_HOST, timeout=90.0)

                    def _run_ollama(use_thinking: bool) -> tuple[str, Optional[str]]:
                        options = {
                            "temperature": max(ANSWER_TEMPERATURE, 0.6) if use_thinking else max(ANSWER_TEMPERATURE, 0.25),
                            "top_p": 0.95 if use_thinking else 0.9,
                            "repeat_penalty": 1.1,
                            "num_predict": token_budget,
                            "num_ctx": OLLAMA_NUM_CTX,
                        }
                        try:
                            stream = client.chat(
                                model=target_model,
                                messages=messages,
                                stream=True,
                                think=use_thinking,
                                options=options,
                            )
                        except TypeError:
                            stream = client.chat(
                                model=target_model,
                                messages=messages,
                                stream=True,
                                options=options,
                            )

                        splitter = ThinkStreamSplitter()
                        thinking_parts: List[str] = []
                        content = ""
                        think_aborted = False
                        for ev in stream:
                            msg = getattr(ev, "message", None) or (ev.get("message") if isinstance(ev, dict) else None)
                            if not msg:
                                continue
                            t_piece = getattr(msg, "thinking", None) if not isinstance(msg, dict) else msg.get("thinking")
                            if t_piece:
                                thinking_parts.append(t_piece)
                                if use_thinking:
                                    q.put({"type": "thinking", "delta": t_piece})
                                think_so_far = "".join(thinking_parts)
                                if len(think_so_far) > 6000 or ("\n" in t_piece and find_loop_cut(think_so_far) is not None):
                                    think_aborted = True
                                    break
                            c_piece = getattr(msg, "content", None) if not isinstance(msg, dict) else msg.get("content")
                            if c_piece:
                                for kind, delta_text in splitter.feed(c_piece):
                                    if kind == "thinking":
                                        thinking_parts.append(delta_text)
                                        if use_thinking:
                                            q.put({"type": "thinking", "delta": delta_text})
                                    else:
                                        content += delta_text
                                        q.put({"type": "content", "delta": delta_text})
                                        if "\n" in delta_text:
                                            cut = find_loop_cut(content)
                                            if cut is not None:
                                                content = content[:cut]
                                                break
                                else:
                                    continue
                                break
                        for kind, rem in splitter.flush():
                            if kind == "thinking":
                                thinking_parts.append(rem)
                                if use_thinking:
                                    q.put({"type": "thinking", "delta": rem})
                            else:
                                content += rem
                                q.put({"type": "content", "delta": rem})

                        cut = find_loop_cut(content)
                        if cut is not None:
                            content = content[:cut]
                        inline_think, clean_answer = split_thinking_tags(content)
                        final_think = "".join(thinking_parts).strip() or inline_think
                        if think_aborted:
                            clean_answer = ""
                        return clean_answer, (final_think if use_thinking else None)

                    clean_answer, final_think = _run_ollama(req.thinking)
                    if not clean_answer and req.thinking:
                        clean_answer, _ = _run_ollama(False)
                    q.put({
                        "type": "done",
                        "answer": clean_answer,
                        "thinking_content": final_think,
                        "model_used": f"ollama/{target_model}",
                    })
                    return

                # LM Studio / OpenAI-compatible
                client = _get_lmstudio_client()
                stream = client.chat.completions.create(
                    model=target_model,
                    messages=messages,
                    temperature=max(ANSWER_TEMPERATURE, 0.2),
                    max_tokens=token_budget,
                    frequency_penalty=0.15,
                    stream=True,
                )
                splitter = ThinkStreamSplitter()
                thinking_parts: List[str] = []
                content = ""
                for chunk in stream:
                    delta = chunk.choices[0].delta if chunk.choices else None
                    if not delta:
                        continue
                    r_piece = getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None)
                    if r_piece:
                        thinking_parts.append(r_piece)
                        if req.thinking:
                            q.put({"type": "thinking", "delta": r_piece})
                    if delta.content:
                        for kind, delta_text in splitter.feed(delta.content):
                            if kind == "thinking":
                                thinking_parts.append(delta_text)
                                if req.thinking:
                                    q.put({"type": "thinking", "delta": delta_text})
                            else:
                                content += delta_text
                                q.put({"type": "content", "delta": delta_text})
                                if "\n" in delta_text:
                                    cut = find_loop_cut(content)
                                    if cut is not None:
                                        content = content[:cut]
                                        break
                        else:
                            continue
                        break
                for kind, rem in splitter.flush():
                    if kind == "thinking":
                        thinking_parts.append(rem)
                        if req.thinking:
                            q.put({"type": "thinking", "delta": rem})
                    else:
                        content += rem
                        q.put({"type": "content", "delta": rem})

                cut = find_loop_cut(content)
                if cut is not None:
                    content = content[:cut]
                inline_think, clean_answer = split_thinking_tags(content)
                final_think = "".join(thinking_parts).strip() or inline_think
                q.put({
                    "type": "done",
                    "answer": clean_answer,
                    "thinking_content": final_think if req.thinking else None,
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
