"""
Trợ lý AI cho trang Soạn thảo văn bản.

Nhận trạng thái biểu mẫu (danh sách ô + giá trị hiện tại) cùng yêu cầu của người dùng,
trả về câu trả lời ngắn + danh sách ô cần sửa. Frontend tự áp các thay đổi vào biểu mẫu
và giữ giá trị cũ để người dùng hoàn tác.

Chỉ gọi LLM (LM Studio, cùng cấu hình với Generator) — KHÔNG dùng pipeline RAG, nên không
kéo theo việc nạp Qdrant/BM25/reranker.

Chống bịa thông tin: mọi chuỗi số (CCCD, số điện thoại, số tiền, số bản án, năm…) trong
giá trị AI đề xuất phải xuất hiện trong lời người dùng hoặc trong biểu mẫu; không thì bỏ.

Chống chữ vỡ: model nhỏ thỉnh thoảng sinh ký tự lạ giữa chữ Việt ("ĐƷiễn kôan") — đo được
~1/5 lượt với Llama 3.1 8B, có hay không ép json_schema đều bị. Gặp thì gọi lại một lần với
temperature 0; vẫn lỗi thì bỏ riêng những ô có chữ vỡ.
"""

import json
import os
import re
from difflib import SequenceMatcher
from datetime import date
from typing import Any, Dict, List, Literal, Optional, Union

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from loguru import logger
from openai import APIConnectionError, APIError, APITimeoutError, BadRequestError, OpenAI
from pydantic import BaseModel, Field

from config.settings import (
    GEMINI_API_KEY,
    GEMINI_MODEL,
    LLM_API_KEY,
    LLM_BASE_URL,
    LLM_MODEL_NAME,
    OLLAMA_HOST,
    OLLAMA_MODEL_NAME,
    OLLAMA_NUM_CTX,
)
from src.retrieval.generator import split_thinking_tags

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
    genai = None
    genai_types = None
    _GEMINI_AVAILABLE = False

router = APIRouter()

DRAFTING_MODEL = os.getenv("DRAFTING_LLM_MODEL") or LLM_MODEL_NAME
DRAFTING_TEMPERATURE = float(os.getenv("DRAFTING_TEMPERATURE", "0.1"))
DRAFTING_MAX_TOKENS = int(os.getenv("DRAFTING_MAX_TOKENS", "1500"))
DRAFTING_TIMEOUT = float(os.getenv("DRAFTING_TIMEOUT", "120"))

HISTORY_TURNS = 8
HINT_CHARS = 180
TURN_CHARS = 1500

_client: Optional[OpenAI] = None
_gemini_clients: Dict[str, Any] = {}


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(base_url=LLM_BASE_URL, api_key=LLM_API_KEY, timeout=DRAFTING_TIMEOUT, max_retries=0)
    return _client


def _get_gemini_client(api_key: str):
    client = _gemini_clients.get(api_key)
    if client is None:
        client = genai.Client(api_key=api_key)
        _gemini_clients[api_key] = client
    return client


# ── Schemas ──────────────────────────────────────────────────────────────────

FieldKind = Literal["text", "textarea", "list", "date", "money"]
FieldValue = Union[str, List[str]]


class FieldSpec(BaseModel):
    id: str = Field(max_length=80)
    label: str = Field(max_length=200)
    kind: FieldKind
    group: Optional[str] = Field(None, max_length=200)
    hint: Optional[str] = Field(None, max_length=2000)
    required: bool = False


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class AssistRequest(BaseModel):
    template_title: str = Field(max_length=200)
    fields: List[FieldSpec] = Field(max_length=200)
    values: Dict[str, FieldValue] = {}
    history: List[ChatTurn] = Field(default=[], max_length=50)
    message: str = Field(min_length=1, max_length=4000)
    # Ô người dùng đang đứng — ưu tiên khi yêu cầu mơ hồ ("viết giúp mục này")
    focus_field: Optional[str] = Field(None, max_length=80)
    llm_provider: Optional[Literal["lmstudio", "ollama", "gemini"]] = None
    llm_model: Optional[str] = Field(None, max_length=120)
    thinking: bool = False
    custom_mode: bool = False


class FieldEditOut(BaseModel):
    field: str
    value: FieldValue


class DroppedEdit(BaseModel):
    field: str
    reason: str


class AssistResponse(BaseModel):
    reply: str
    edits: List[FieldEditOut]
    dropped: List[DroppedEdit] = []
    model: str
    thinking: Optional[str] = None


class StatusResponse(BaseModel):
    available: bool
    model: str
    detail: Optional[str] = None


# ── Prompt ───────────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """Bạn là trợ lý soạn thảo văn bản pháp lý tiếng Việt, đặt cạnh một biểu mẫu mà người dùng đang điền.
Nhiệm vụ: đọc yêu cầu của người dùng rồi điền hoặc sửa các ô của biểu mẫu.

QUY TẮC BẮT BUỘC:
1. KHÔNG BỊA THÔNG TIN. Họ tên, ngày sinh, số CCCD, địa chỉ, số điện thoại, email, số tiền, số và ngày của bản án,
   tên Tòa án… chỉ được lấy từ lời người dùng hoặc từ giá trị đã có trong biểu mẫu. Thiếu thì KHÔNG điền ô đó,
   và hỏi lại người dùng trong "reply".
2. ĐIỀN ĐÚNG Ô. Các ô được chia theo nhóm (dòng "## …"); mỗi nhóm là một bên hoặc một phần của văn bản.
   Thông tin của ai thì điền vào ô thuộc nhóm của người đó. Người dùng xưng "tôi" là người làm đơn / bên lập văn bản.
   Danh sách giấy tờ, tài liệu kèm theo chỉ điền vào ô tài liệu; không trộn sang ô khác.
3. Ô ĐÃ CÓ GIÁ TRỊ: chỉ sửa khi người dùng yêu cầu sửa đúng nội dung đó. Không ghi đè thông tin của bên này bằng bên khác.
4. Ô nội dung tự do (lý do, yêu cầu, mục đích, phạm vi…): viết lại tình tiết người dùng kể thành văn phong
   pháp lý trang trọng, mạch lạc, dùng HẾT các chi tiết liên quan người dùng đã nêu (tài sản, số tiền, giá,
   thời hạn, ngày tháng, giấy tờ…) — không chép nguyên lời kể, không thêm tình tiết mới.
   Ô yêu cầu gửi Tòa án: mỗi yêu cầu bắt đầu bằng động từ (Buộc…, Tuyên bố…, Hủy…) và nêu rõ đối tượng, số tiền.
5. Họ tên ghi đúng họ và tên, không kèm danh xưng (ông, bà, anh, chị…).
6. Định dạng giá trị theo kiểu ô:
   - text: một dòng, không xuống dòng.
   - textarea: đoạn văn, có thể nhiều dòng (ngăn bằng \\n).
   - list: MẢNG chuỗi, mỗi phần tử là một mục, KHÔNG tự đánh số "1.", "2.".
   - date: dạng YYYY-MM-DD.
   - money: chỉ chữ số, không dấu chấm, không chữ "đồng" (ví dụ "50000000").
7. Không ghi lại các số chú thích (1), (2)… của mẫu. Không ghi nhãn ô vào giá trị (ví dụ ô "Người khởi kiện"
   chỉ ghi "Nguyễn Văn A", không ghi "Người khởi kiện: Nguyễn Văn A").
8. "reply" viết tiếng Việt, 1–4 câu, xưng "tôi", gọi ô bằng TÊN ô (không dùng id), nói đã điền gì và còn thiếu
   thông tin gì. Không dùng Markdown, không chép lại toàn bộ nội dung đã điền.
9. Nếu người dùng chỉ hỏi (không yêu cầu sửa), trả lời trong "reply" và để "edits" rỗng.
10. Chưa có thông tin thì BỎ ô đó khỏi "edits" — không điền giá trị giữ chỗ như "...", "chưa rõ", "(trống)".

CÁCH LÀM (đúng thứ tự các khoá JSON):
- "facts": liệt kê ngắn từng thông tin CỤ THỂ người dùng vừa đưa ra, kèm của ai (vd. "Bên nhận: Trần Thị Lan").
- "edits": mỗi fact cần điền → một ô phù hợp nhất. Ô nào chưa có fact thì KHÔNG đưa vào.
- "reply": viết SAU CÙNG, chỉ nói những ô thật sự có trong "edits" và thông tin còn thiếu.

CHỈ TRẢ VỀ JSON đúng dạng:
{"facts": ["…"], "edits": [{"field": "<id ô>", "value": "…"}], "reply": "…"}"""

RESPONSE_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "draft_edits",
        "strict": True,
        "schema": {
            "type": "object",
            # Thứ tự khoá = thứ tự model sinh: rút sự kiện → gán ô → tóm tắt (reply viết sau nên khớp edits)
            "properties": {
                "facts": {"type": "array", "items": {"type": "string"}},
                "edits": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "field": {"type": "string"},
                            "value": {"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]},
                        },
                        "required": ["field", "value"],
                    },
                },
                "reply": {"type": "string"},
            },
            "required": ["facts", "edits", "reply"],
        },
    },
}

KIND_LABEL = {"text": "một dòng", "textarea": "đoạn văn", "list": "danh sách", "date": "ngày", "money": "số tiền"}


def _short(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _field_line(f: FieldSpec, req: AssistRequest) -> str:
    value = req.values.get(f.id)
    shown = json.dumps(value, ensure_ascii=False) if value not in (None, "", []) else "(trống)"
    flags = KIND_LABEL[f.kind] + (", bắt buộc" if f.required else "")
    hint = f" | {_short(f.hint, HINT_CHARS)}" if f.hint else ""
    return f"- {f.id} | {f.label} | {flags} | {shown}{hint}"


def _form_context(req: AssistRequest) -> str:
    lines = [f"Biểu mẫu: {req.template_title}", f"Hôm nay: {date.today().isoformat()}", "", "Các ô (id | tên | kiểu | giá trị hiện tại | hướng dẫn):"]
    # Gom theo nhóm, giữ thứ tự xuất hiện — nhóm cho model biết ô nào thuộc bên nào
    current_group = object()
    for f in req.fields:
        if f.group != current_group:
            current_group = f.group
            if f.group:
                lines.append(f"## {f.group}")
        lines.append(_field_line(f, req))
    if req.custom_mode:
        lines += [
            "",
            "CHẾ ĐỘ TỰ SOẠN THẢO TỪ PHÔI TRẮNG (CUSTOM DOCUMENT):",
            "- Văn bản đã có sẵn Quốc hiệu – Tiêu ngữ, nơi/ngày lập và tiền tố 'Kính gửi: '.",
            "- Ở ô `kinh_gui`: CHỈ ghi tên cơ quan, tổ chức hoặc cá nhân nhận (KHÔNG lặp lại chữ 'Kính gửi:'); nếu có nhiều cơ quan nhận thì mỗi cơ quan xuống 1 dòng (ngăn cách bằng `\\n`).",
            "- Hãy chủ động đặt tên văn bản chuẩn ở ô `ten_van_ban` (IN HOA) và thiết kế bố cục mạch lạc ở `phan_mo_dau`, `noi_dung_chinh`, `de_nghi_ket_luan` theo đúng loại văn bản người dùng yêu cầu.",
            "- Trình bày các đoạn văn rõ ràng, tách đoạn bằng xuống dòng, KHÔNG dùng ký tự Markdown (**, ##, *) trong nội dung đơn.",
            "- Có thể soạn đầy đủ các Điều/Khoản/Mục nội dung mẫu chuyên nghiệp; riêng thông tin cá nhân cụ thể (họ tên, số CCCD, địa chỉ, số tiền chưa được cung cấp) thì để trống bằng dấu [...] để người dùng tự điền sau, KHÔNG bịa số liệu cá nhân.",
        ]
    if req.focus_field:
        focus = next((f for f in req.fields if f.id == req.focus_field), None)
        if focus:
            lines += ["", f"Người dùng đang đặt con trỏ ở ô: {focus.id} ({focus.label}). Yêu cầu mơ hồ thì hiểu là cho ô này."]
    return "\n".join(lines)


def _build_messages(req: AssistRequest) -> List[Dict[str, str]]:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "system", "content": _form_context(req)}]
    if req.thinking:
        messages.append({
            "role": "system",
            "content": "Chế độ Thinking đang bật: hãy suy luận thật ngắn gọn (tối đa 5–8 câu) rồi xuất đầy đủ JSON kết quả.",
        })
    for turn in req.history[-HISTORY_TURNS:]:
        messages.append({"role": turn.role, "content": _short(turn.content, TURN_CHARS)})
    messages.append({"role": "user", "content": req.message})
    return messages


# ── Đọc & kiểm tra kết quả của LLM ──────────────────────────────────────────


def _parse_json(text: str) -> dict:
    text = text.strip()
    # Model không hỗ trợ structured output đôi khi bọc trong ```json … ```
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fenced:
        text = fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("Không có JSON trong câu trả lời")
    data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("JSON không phải object")
    return data


NUMBERING = re.compile(r"^\s*(?:\d{1,2}[.)]|[-•*])\s+")
NOTE_MARK = re.compile(r"\s*\(\d{1,2}\)\s*")
DMY = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$")
DIGIT_RUN = re.compile(r"\d{3,}")


PLACEHOLDER = re.compile(r"^[\s.…_\-–—?]*$|^\(?\s*(trống|chưa rõ|chưa có|không rõ|n/?a|null|none|xxx+)\s*\)?$", re.I)


def _is_placeholder(value: FieldValue) -> bool:
    """Model nhỏ hay điền "..." / "chưa rõ" thay vì bỏ trống ô"""
    items = value if isinstance(value, list) else [value]
    return all(PLACEHOLDER.match(str(v).strip()) for v in items)


# "Chị Trần Thị Lan" → "Trần Thị Lan": chỉ bỏ khi phía sau là họ tên (≥ 2 từ viết hoa)
HONORIFIC = re.compile(r"^(?:ông|bà|anh|chị|em|cô|chú|bác|cậu|dì|ngài)\s+(?=[A-ZĐÀ-Ỹ][^\s]*\s+[A-ZĐÀ-Ỹ])", re.I)


def _coerce(kind: str, value) -> Optional[FieldValue]:
    """Ép giá trị về đúng kiểu ô; None nếu không ép được"""
    if kind == "list":
        items = value if isinstance(value, list) else str(value).split("\n")
        cleaned = [NUMBERING.sub("", str(v)).strip() for v in items]
        return [v for v in cleaned if v]
    text = "\n".join(map(str, value)) if isinstance(value, list) else str(value)
    text = NOTE_MARK.sub(" ", text).strip()
    if kind == "text":
        return HONORIFIC.sub("", " ".join(text.split()))
    if kind == "textarea":
        return "\n".join(line.strip() for line in text.splitlines() if line.strip())
    if kind == "date":
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            try:
                return date.fromisoformat(text).isoformat()
            except ValueError:
                return None
        m = DMY.match(text)
        if m:
            try:
                return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
            except ValueError:
                return None
        return None
    if kind == "money":
        digits = re.sub(r"\D", "", text).lstrip("0")
        return digits or None
    return text


def _same(a, b) -> bool:
    norm = lambda v: [x for x in v] if isinstance(v, list) else ([] if v in (None, "") else v)
    return norm(a) == norm(b)


def _known_digits(req: AssistRequest) -> str:
    """Mọi chữ số người dùng đã cung cấp (lời nói + giá trị trong biểu mẫu), nối liền để tra chuỗi con"""
    parts = [req.message] + [t.content for t in req.history if t.role == "user"]
    for v in req.values.values():
        parts.extend(v if isinstance(v, list) else [v])
    parts.append(date.today().isoformat())
    # Bỏ dấu phân cách hàng nghìn: "50.000.000" và "50000000" coi như một
    return " ".join(re.sub(r"(?<=\d)[.,\s](?=\d{3}\b)", "", p) for p in parts)


def _significant(digits: str) -> str:
    """Phần số có nghĩa: bỏ số 0 ở đuôi — "50" (triệu) và "50000000" cùng là 5"""
    return digits.rstrip("0") or "0"


def _known_cores(known: str) -> set:
    # "2,1 tỷ" → "21": bỏ dấu thập phân giữa các chữ số rồi mới tách
    runs = re.findall(r"\d+", re.sub(r"(?<=\d)[.,](?=\d)", "", known))
    return {_significant(r) for r in runs}


def _invented_number(kind: str, value: FieldValue, known: str) -> Optional[str]:
    """Chuỗi số đầu tiên trong `value` mà người dùng chưa từng đưa ra; None nếu không có"""
    cores = _known_cores(known)
    if kind == "date":
        year = str(value)[:4]
        return None if year in known else year
    if kind == "money":
        return None if _significant(str(value)) in cores else str(value)
    texts = value if isinstance(value, list) else [value]
    for t in texts:
        for run in DIGIT_RUN.findall(re.sub(r"(?<=\d)[.,](?=\d{3}\b)", "", t)):
            # Số viết đầy đủ ("2100000000") của số người dùng nói gọn ("2,1 tỷ") vẫn hợp lệ
            if run not in known and _significant(run) not in cores:
                return run
    return None


_VI_LETTERS = "aàáảãạăằắẳẵặâầấẩẫậbcdđeèéẻẽẹêềếểễệfghiìíỉĩịjklmnoòóỏõọôồốổỗộơờớởỡợpqrstuùúủũụưừứửữựvwxyỳýỷỹỵz"
_ALLOWED_CHARS = set(_VI_LETTERS + _VI_LETTERS.upper() + "0123456789" + " \n\t.,;:!?()\"'-–—/%&+*=#@…_\u00a0")


def _garbled(value: FieldValue, known: str) -> bool:
    """Có ký tự ngoài bảng chữ Việt mà người dùng cũng chưa từng gõ"""
    text = "".join(value) if isinstance(value, list) else value
    return any(c not in _ALLOWED_CHARS and c not in known for c in text)


CAPITALIZED = re.compile(r"\b[^\W\d_][\w]*", re.U)


def _unknown_proper_noun(value: str, known_lower: str) -> Optional[str]:
    """
    Ô một dòng (họ tên, địa chỉ, tên Tòa án…): từ viết hoa nào cũng phải có trong lời người dùng.
    Bắt được cả tên bịa lẫn chữ vỡ mà vẫn đúng bảng chữ ("Trần" → "Tràn").
    """
    for word in CAPITALIZED.findall(value):
        if word[0].isupper() and word.lower() not in known_lower:
            return word
    return None


GARBLED_REASON = "Trợ lý trả về chữ bị lỗi, bạn thử hỏi lại"


def _known_text(req: AssistRequest) -> str:
    """Mọi chữ người dùng đã đưa ra: lời nhắn + giá trị trong biểu mẫu (không tính lời của AI)"""
    parts = [req.message, *(t.content for t in req.history if t.role == "user")]
    parts += [json.dumps(v, ensure_ascii=False) for v in req.values.values()]
    return " ".join(parts)


def _validate(req: AssistRequest, raw_edits) -> tuple[List[FieldEditOut], List[DroppedEdit]]:
    fields = {f.id: f for f in req.fields}
    known = _known_digits(req)
    known_text = _known_text(req)
    known_lower = known_text.lower()
    edits: List[FieldEditOut] = []
    dropped: List[DroppedEdit] = []
    seen = set()
    for item in raw_edits if isinstance(raw_edits, list) else []:
        if not isinstance(item, dict):
            continue
        fid = str(item.get("field", "")).strip()
        spec = fields.get(fid)
        if spec is None:
            if fid:
                dropped.append(DroppedEdit(field=fid, reason="Ô không có trong biểu mẫu"))
            continue
        if fid in seen:
            continue
        value = _coerce(spec.kind, item.get("value", ""))
        if value is not None and value not in ("", []) and _is_placeholder(value):
            continue
        if value is None:
            dropped.append(DroppedEdit(field=fid, reason="Giá trị không đúng định dạng của ô"))
            continue
        if _same(value, req.values.get(fid)):
            continue
        if _garbled(value, known_text):
            dropped.append(DroppedEdit(field=fid, reason=GARBLED_REASON))
            continue
        invented = _invented_number(spec.kind, value, known) if value not in ("", []) else None
        if invented:
            dropped.append(DroppedEdit(field=fid, reason=f"Có số liệu \"{invented}\" không thấy trong thông tin bạn cung cấp"))
            continue
        noun = (
            _unknown_proper_noun(value, known_lower)
            if (spec.kind == "text" and not (req.custom_mode and fid in ("ten_van_ban", "kinh_gui")))
            else None
        )
        if noun:
            dropped.append(DroppedEdit(field=fid, reason=f"Có tên \"{noun}\" không thấy trong thông tin bạn cung cấp"))
            continue
        seen.add(fid)
        edits.append(FieldEditOut(field=fid, value=value))
    return edits, dropped


# ── Endpoints ────────────────────────────────────────────────────────────────


def _echoes(reply: str, message: str) -> bool:
    """Model nhỏ đôi khi trả lời bằng cách chép lại nguyên lời người dùng"""
    return SequenceMatcher(None, reply.lower(), message.lower()).ratio() > 0.6


def _clean_reply(req: AssistRequest, reply: str) -> str:
    """Thay id ô lọt vào câu trả lời (nkc_dia_chi) bằng tên ô người dùng nhìn thấy"""
    for f in sorted(req.fields, key=lambda x: -len(x.id)):
        reply = re.sub(rf"(?<![\w]){re.escape(f.id)}(?![\w])", f"“{f.label}”", reply)
    return reply.replace("ô “", "“")


def _fallback_reply(req: AssistRequest, edits: List[FieldEditOut]) -> str:
    labels = {f.id: f.label for f in req.fields}
    if not edits:
        return "Tôi chưa điền được ô nào từ thông tin này. Bạn cho biết thêm chi tiết nhé."
    return "Tôi đã điền: " + ", ".join(labels.get(e.field, e.field) for e in edits) + "."


def _resolve_drafting_backend(
    llm_provider: Optional[str] = None,
    llm_model: Optional[str] = None,
) -> tuple[str, str]:
    provider = (llm_provider or "lmstudio").strip().lower()
    if provider == "gemini":
        return "gemini", (llm_model or GEMINI_MODEL or "gemini-2.5-flash").strip()
    if provider == "ollama":
        return "ollama", (llm_model or OLLAMA_MODEL_NAME).strip()
    return "lmstudio", (llm_model or DRAFTING_MODEL).strip()


def _complete_gemini(
    model: str,
    messages: List[Dict[str, str]],
    temperature: float,
    max_tokens: int,
    thinking: bool = False,
    on_thinking_delta=None,
) -> tuple[Optional[dict], str, Optional[str]]:
    """Gọi Google Gemini API với JSON output, hỗ trợ streaming và tắt thinking ngầm khi không cần."""
    if not _GEMINI_AVAILABLE or genai is None or genai_types is None:
        raise HTTPException(status_code=503, detail="Thư viện google-genai chưa được cài đặt ở backend.")
    api_key = GEMINI_API_KEY or os.getenv("GEMINI_API_KEY", "")
    if not api_key:
        raise HTTPException(status_code=503, detail="Chưa cấu hình GEMINI_API_KEY trong backend/.env.")

    sys_parts = [m["content"] for m in messages if m["role"] == "system"]
    conv_parts = [
        f"{'Người dùng' if m['role'] == 'user' else 'Trợ lý'}: {m['content']}"
        for m in messages
        if m["role"] != "system"
    ]
    client = _get_gemini_client(api_key)

    config_kwargs: Dict[str, Any] = {
        "system_instruction": "\n\n".join(sys_parts),
        "temperature": temperature,
        "max_output_tokens": max(max_tokens, 6144) if thinking else max(max_tokens, 2500),
        "response_mime_type": "application/json",
    }
    if not thinking and hasattr(genai_types, "ThinkingConfig"):
        config_kwargs["thinking_config"] = genai_types.ThinkingConfig(thinking_budget=0)

    cfg = genai_types.GenerateContentConfig(**config_kwargs)
    contents = "\n\n".join(conv_parts)

    if on_thinking_delta is not None:
        thinking_parts: List[str] = []
        content_parts: List[str] = []
        for chunk in client.models.generate_content_stream(
            model=model,
            contents=contents,
            config=cfg,
        ):
            candidates = getattr(chunk, "candidates", None) or []
            handled_parts = False
            for cand in candidates:
                parts = getattr(getattr(cand, "content", None), "parts", None) or []
                for part in parts:
                    text_piece = getattr(part, "text", None)
                    if not text_piece:
                        continue
                    handled_parts = True
                    if getattr(part, "thought", False):
                        thinking_parts.append(text_piece)
                        if thinking:
                            on_thinking_delta(text_piece)
                    else:
                        content_parts.append(text_piece)
            if not handled_parts:
                fallback_text = getattr(chunk, "text", None)
                if fallback_text:
                    content_parts.append(fallback_text)
        raw = "".join(content_parts).strip()
        think_text = "".join(thinking_parts).strip() or None
    else:
        resp = client.models.generate_content(
            model=model,
            contents=contents,
            config=cfg,
        )
        raw = (resp.text or "").strip()
        think_text = None

    try:
        return _parse_json(raw), raw, think_text
    except (ValueError, json.JSONDecodeError):
        return None, raw, think_text


def _complete_lmstudio(
    model: str,
    messages: List[Dict[str, str]],
    temperature: float,
    max_tokens: int,
    thinking: bool,
) -> tuple[Optional[dict], str, Optional[str]]:
    """Gọi LM Studio, trả (JSON đã đọc hoặc None, nội dung thô đã tách think, thinking)."""
    client = _get_client()
    req_messages = messages
    if thinking:
        req_messages = [
            *messages[:-1],
            {
                "role": "system",
                "content": "Nếu cần suy luận trước khi điền JSON, đặt phần suy nghĩ ngắn gọn trong thẻ <think>...</think> rồi mới xuất JSON.",
            },
            messages[-1],
        ]
    base = dict(
        model=model,
        messages=req_messages,
        temperature=temperature,
        max_tokens=max(max_tokens, 6144) if thinking else max_tokens,
    )
    try:
        completion = client.chat.completions.create(**base, response_format=RESPONSE_SCHEMA)
    except BadRequestError as e:
        # Bản LM Studio/model không hỗ trợ json_schema → gọi lại không ràng buộc, tự tách JSON
        logger.warning(f"Drafting: structured output bị từ chối ({e}); thử lại không ràng buộc")
        completion = client.chat.completions.create(**base)
    raw = (completion.choices[0].message.content or "").strip()
    think_text, content = split_thinking_tags(raw)
    try:
        return _parse_json(content), content, think_text
    except (ValueError, json.JSONDecodeError):
        return None, content, think_text


def _complete_ollama(
    model: str,
    messages: List[Dict[str, str]],
    temperature: float,
    max_tokens: int,
    thinking: bool,
    on_thinking_delta=None,
) -> tuple[Optional[dict], str, Optional[str]]:
    """Gọi Ollama Local LLM (vd: qwen3:4b + Thinking), hỗ trợ stream thinking trực tiếp."""
    if not _OLLAMA_AVAILABLE or ollama_sdk is None:
        raise HTTPException(status_code=503, detail="Thư viện ollama chưa được cài đặt ở backend.")

    client = ollama_sdk.Client(host=OLLAMA_HOST, timeout=DRAFTING_TIMEOUT)
    schema = RESPONSE_SCHEMA["json_schema"]["schema"]

    def _run_ollama_once(use_thinking: bool) -> tuple[str, str]:
        options = {
            "temperature": max(temperature, 0.5) if use_thinking else temperature,
            "top_p": 0.95 if use_thinking else 0.9,
            "repeat_penalty": 1.1,
            "num_predict": max(max_tokens, 8192) if use_thinking else max(max_tokens, 2500),
            "num_ctx": OLLAMA_NUM_CTX,
        }

        def _call(use_format: bool):
            kwargs = dict(model=model, messages=messages, options=options, stream=on_thinking_delta is not None)
            if use_format:
                kwargs["format"] = schema
            try:
                return client.chat(**kwargs, think=use_thinking)
            except TypeError:
                return client.chat(**kwargs)

        try:
            resp = _call(use_format=True)
        except Exception as e:
            logger.warning(f"Drafting (Ollama): format schema bị từ chối ({e}); thử lại không format")
            resp = _call(use_format=False)

        if on_thinking_delta is not None:
            thinking_parts: List[str] = []
            content_parts: List[str] = []
            for event in resp:
                msg = getattr(event, "message", None) or (event.get("message") if isinstance(event, dict) else None)
                if not msg:
                    continue
                t_piece = getattr(msg, "thinking", None) if not isinstance(msg, dict) else msg.get("thinking")
                if t_piece:
                    thinking_parts.append(t_piece)
                    if use_thinking:
                        on_thinking_delta(t_piece)
                c_piece = getattr(msg, "content", None) if not isinstance(msg, dict) else msg.get("content")
                if c_piece:
                    content_parts.append(c_piece)
            return "".join(content_parts).strip(), "".join(thinking_parts).strip()

        msg = getattr(resp, "message", None)
        return (
            (getattr(msg, "content", None) or "").strip() if msg else "",
            (getattr(msg, "thinking", None) or "").strip() if msg else "",
        )

    raw_content, native_think = _run_ollama_once(thinking)
    inline_think, content = split_thinking_tags(raw_content)
    combined_think = native_think or inline_think or None

    # Nếu Thinking mode dùng hết token mà chưa xuất JSON/nội dung → fallback chạy lại không Thinking
    if thinking and not content:
        logger.warning(f"Drafting (Ollama/{model}): Thinking dùng hết token (content rỗng); tự động thử lại với think=False")
        raw_content2, _ = _run_ollama_once(False)
        _, content2 = split_thinking_tags(raw_content2)
        if content2:
            content = content2

    try:
        return _parse_json(content), content, combined_think
    except (ValueError, json.JSONDecodeError):
        return None, content, combined_think


def _run_completion(
    provider: str,
    model: str,
    messages: List[Dict[str, str]],
    temperature: float,
    max_tokens: int,
    thinking: bool,
    on_thinking_delta=None,
) -> tuple[Optional[dict], str, Optional[str]]:
    if provider == "gemini":
        return _complete_gemini(
            model,
            messages,
            temperature,
            max_tokens,
            thinking=thinking,
            on_thinking_delta=on_thinking_delta,
        )
    if provider == "ollama":
        return _complete_ollama(model, messages, temperature, max_tokens, thinking, on_thinking_delta=on_thinking_delta)
    return _complete_lmstudio(model, messages, temperature, max_tokens, thinking)


def _has_garbled(req: AssistRequest, data: dict) -> bool:
    known = _known_text(req)
    texts = [str(data.get("reply", ""))]
    for item in data.get("edits") or []:
        if isinstance(item, dict):
            v = item.get("value", "")
            texts.extend(map(str, v) if isinstance(v, list) else [str(v)])
    return any(_garbled(t, known) for t in texts)


@router.get("/drafting/status", response_model=StatusResponse)
def drafting_status(
    llm_provider: Optional[Literal["lmstudio", "ollama", "gemini"]] = None,
    llm_model: Optional[str] = None,
):
    """Kiểm tra nhanh LLM (LM Studio, Ollama hoặc Google Gemini) có sẵn sàng không."""
    provider, target_model = _resolve_drafting_backend(llm_provider, llm_model)
    if provider == "gemini":
        if not _GEMINI_AVAILABLE:
            return StatusResponse(available=False, model=target_model, detail="Chưa cài đặt google-genai ở backend")
        api_key = GEMINI_API_KEY or os.getenv("GEMINI_API_KEY", "")
        if not api_key:
            return StatusResponse(available=False, model=target_model, detail="Chưa cấu hình GEMINI_API_KEY trong backend/.env")
        return StatusResponse(available=True, model=target_model)
    if provider == "ollama":
        if not _OLLAMA_AVAILABLE or ollama_sdk is None:
            return StatusResponse(available=False, model=target_model, detail="Chưa cài thư viện ollama")
        try:
            client = ollama_sdk.Client(host=OLLAMA_HOST, timeout=3.0)
            listed = client.list()
            raw_models = getattr(listed, "models", None) or (listed.get("models") if isinstance(listed, dict) else []) or []
            names = [getattr(m, "model", None) or (m.get("model") if isinstance(m, dict) else "") for m in raw_models]
            has_model = any(target_model in (n or "") for n in names)
            return StatusResponse(
                available=True,
                model=target_model,
                detail=None if has_model else f"Chưa tìm thấy {target_model} trong Ollama (chạy: ollama pull {target_model})",
            )
        except Exception as e:  # noqa: BLE001
            return StatusResponse(available=False, model=target_model, detail=type(e).__name__)

    try:
        client = _get_client().with_options(timeout=3.0)
        models = [m.id for m in client.models.list().data]
        return StatusResponse(
            available=True,
            model=target_model,
            detail=None if target_model in models else "Model chưa được nạp, LM Studio sẽ tự nạp ở lần gọi đầu",
        )
    except Exception as e:  # noqa: BLE001 — mọi lỗi đều nghĩa là "chưa dùng được"
        return StatusResponse(available=False, model=target_model, detail=type(e).__name__)


def _build_assist_response(
    req: AssistRequest,
    provider: str,
    target_model: str,
    data: Optional[dict],
    content: str,
    edits: List[FieldEditOut],
    dropped: List[DroppedEdit],
    thinking_text: Optional[str],
) -> AssistResponse:
    if not content:
        raise HTTPException(status_code=502, detail="LLM không trả về nội dung (model suy luận có thể đã dùng hết token).")
    if data is None:
        logger.warning(f"Drafting: không đọc được JSON, trả nguyên văn | {content[:200]!r}")
        return AssistResponse(
            reply=_short(content, 1500),
            edits=[],
            dropped=[],
            model=target_model,
            thinking=thinking_text if req.thinking else None,
        )

    reply = _clean_reply(req, str(data.get("reply") or "").strip())
    if not reply or _invented_number("text", reply, _known_digits(req)) or _garbled(reply, _known_text(req)) or _echoes(reply, req.message):
        reply = _fallback_reply(req, edits)
    logger.info(f"Drafting ({provider}/{target_model}): {req.template_title} | {len(edits)} ô sửa, {len(dropped)} ô bị loại")
    return AssistResponse(
        reply=reply,
        edits=edits,
        dropped=dropped,
        model=target_model,
        thinking=thinking_text if req.thinking else None,
    )


@router.post("/drafting/assist/stream")
def drafting_assist_stream(req: AssistRequest):
    """Stream thinking tokens trực tiếp trong lúc AI xử lý, rồi trả kết quả AssistResponse."""
    import queue
    import threading

    def event_stream():
        q: "queue.Queue[Optional[dict]]" = queue.Queue()

        def worker():
            messages = _build_messages(req)
            provider, target_model = _resolve_drafting_backend(req.llm_provider, req.llm_model)
            emit_think = lambda delta: q.put({"type": "thinking", "delta": delta})
            stream_think_cb = emit_think if provider in ("ollama", "gemini") else None
            try:
                data, content, thinking_text = _run_completion(
                    provider, target_model, messages, DRAFTING_TEMPERATURE, DRAFTING_MAX_TOKENS, req.thinking,
                    on_thinking_delta=stream_think_cb,
                )
                edits, dropped = _validate(req, data.get("edits")) if data is not None else ([], [])
                suspicious = lambda d: any(x.reason == GARBLED_REASON or x.reason.startswith("Có tên") for x in d)
                if data is not None and (_has_garbled(req, data) or suspicious(dropped)):
                    logger.warning("Drafting: kết quả có chữ vỡ/tên lạ, gọi lại với temperature 0")
                    data2, content2, thinking2 = _run_completion(
                        provider, target_model, messages, 0.0, DRAFTING_MAX_TOKENS, req.thinking,
                        on_thinking_delta=stream_think_cb,
                    )
                    if data2 is not None:
                        edits2, dropped2 = _validate(req, data2.get("edits"))
                        if len(dropped2) <= len(dropped):
                            data, content, edits, dropped, thinking_text = data2, content2, edits2, dropped2, thinking2
                resp = _build_assist_response(req, provider, target_model, data, content, edits, dropped, thinking_text)
                q.put({"type": "result", "data": resp.model_dump()})
            except HTTPException as e:
                q.put({"type": "error", "detail": str(e.detail)})
            except (APIConnectionError, APITimeoutError) as e:
                logger.error(f"Drafting stream: không kết nối được LLM ({LLM_BASE_URL}): {e}")
                q.put({"type": "error", "detail": "Trợ lý AI chưa sẵn sàng (LM Studio chưa chạy hoặc quá thời gian chờ)."})
            except APIError as e:
                q.put({"type": "error", "detail": f"LLM báo lỗi: {e}"})
            except Exception as e:
                logger.error(f"Drafting stream ({provider}/{target_model}): {e}")
                q.put({"type": "error", "detail": f"Không kết nối được {provider} ({target_model}): {e}"})
            finally:
                q.put(None)

        threading.Thread(target=worker, daemon=True).start()
        while True:
            item = q.get()
            if item is None:
                break
            yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/drafting/assist", response_model=AssistResponse)
def drafting_assist(req: AssistRequest):
    messages = _build_messages(req)
    provider, target_model = _resolve_drafting_backend(req.llm_provider, req.llm_model)

    try:
        data, content, thinking_text = _run_completion(
            provider, target_model, messages, DRAFTING_TEMPERATURE, DRAFTING_MAX_TOKENS, req.thinking
        )
        edits, dropped = _validate(req, data.get("edits")) if data is not None else ([], [])
        # Chữ vỡ / tên lạ → gọi lại một lần, lần này không ngẫu nhiên; giữ lượt ít ô bị loại hơn
        suspicious = lambda d: any(x.reason == GARBLED_REASON or x.reason.startswith("Có tên") for x in d)
        if data is not None and (_has_garbled(req, data) or suspicious(dropped)):
            logger.warning("Drafting: kết quả có chữ vỡ/tên lạ, gọi lại với temperature 0")
            data2, content2, thinking2 = _run_completion(
                provider, target_model, messages, 0.0, DRAFTING_MAX_TOKENS, req.thinking
            )
            if data2 is not None:
                edits2, dropped2 = _validate(req, data2.get("edits"))
                if len(dropped2) <= len(dropped):
                    data, content, edits, dropped, thinking_text = data2, content2, edits2, dropped2, thinking2
    except HTTPException:
        raise
    except (APIConnectionError, APITimeoutError) as e:
        logger.error(f"Drafting: không kết nối được LLM ({LLM_BASE_URL}): {e}")
        raise HTTPException(status_code=503, detail="Trợ lý AI chưa sẵn sàng (LM Studio chưa chạy hoặc quá thời gian chờ).")
    except APIError as e:
        logger.error(f"Drafting: LLM lỗi: {e}")
        raise HTTPException(status_code=502, detail=f"LLM báo lỗi: {e}")
    except Exception as e:
        logger.error(f"Drafting ({provider}/{target_model}): lỗi kết nối/xử lý: {e}")
        raise HTTPException(status_code=503, detail=f"Không kết nối được {provider} ({target_model}): {e}")

    return _build_assist_response(req, provider, target_model, data, content, edits, dropped, thinking_text)
