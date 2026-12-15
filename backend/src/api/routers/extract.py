import base64
import binascii
import io
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException
from loguru import logger
from pydantic import BaseModel, Field

router = APIRouter()

MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_EXTRACTED_CHARS = 12000
TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".log"}


class ExtractTextRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=255)
    content_base64: str = Field(..., min_length=1)


class ExtractTextResponse(BaseModel):
    filename: str
    file_type: str
    text: str = ""
    char_count: int = 0
    truncated: bool = False
    is_scanned_pdf: bool = False
    warning: Optional[str] = None


def _extract_pdf_text(raw: bytes) -> tuple[str, bool, Optional[str]]:
    """Trích xuất văn bản từ PDF bằng PyMuPDF (fitz). Trả về (text, is_scanned, warning)."""
    try:
        import fitz  # pymupdf
    except ImportError as exc:
        logger.error(f"Thiếu thư viện pymupdf: {exc}")
        raise HTTPException(
            status_code=500,
            detail="Backend chưa cài thư viện pymupdf để đọc tệp .pdf.",
        ) from exc

    doc = fitz.open(stream=raw, filetype="pdf")
    try:
        if doc.needs_pass:
            return (
                "",
                False,
                "Tệp PDF được bảo vệ bằng mật khẩu nên không thể đọc nội dung.",
            )
        pages_text = []
        for page in doc:
            page_txt = (page.get_text("text") or "").strip()
            if page_txt:
                pages_text.append(page_txt)
        full_text = "\n\n".join(pages_text).strip()
        if not full_text:
            return (
                "",
                True,
                "PDF này không có lớp văn bản (có thể là PDF dạng ảnh scan). Hệ thống hiện chưa hỗ trợ OCR.",
            )
        return full_text, False, None
    finally:
        doc.close()


def _extract_docx_text(raw: bytes) -> tuple[str, Optional[str]]:
    """Trích xuất văn bản (đoạn văn + bảng) từ tệp .docx bằng python-docx."""
    try:
        import docx
    except ImportError as exc:
        logger.error(f"Thiếu thư viện python-docx: {exc}")
        raise HTTPException(
            status_code=500,
            detail="Backend chưa cài thư viện python-docx để đọc tệp .docx.",
        ) from exc

    document = docx.Document(io.BytesIO(raw))
    blocks: list[str] = []

    for para in document.paragraphs:
        text = para.text.strip()
        if text:
            blocks.append(text)

    for table in document.tables:
        for row in table.rows:
            cells = [" ".join(cell.text.split()) for cell in row.cells]
            if any(cells):
                blocks.append(" | ".join(cells))

    full_text = "\n".join(blocks).strip()
    if not full_text:
        return "", "Không tìm thấy nội dung văn bản trong tệp .docx này."
    return full_text, None


def _extract_plain_text(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1258", "latin-1"):
        try:
            return raw.decode(encoding).strip()
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace").strip()


@router.post("/extract-text", response_model=ExtractTextResponse)
async def extract_text(payload: ExtractTextRequest):
    """Trích xuất văn bản thuần từ tệp .pdf, .docx hoặc tệp text (.txt, .md, .csv, .json, .log)."""
    filename = Path(payload.filename).name
    ext = Path(filename).suffix.lower()

    if ext == ".doc":
        raise HTTPException(
            status_code=400,
            detail="Định dạng .doc cũ chưa được hỗ trợ. Vui lòng chuyển sang .docx hoặc .pdf.",
        )
    if ext not in {".pdf", ".docx"} and ext not in TEXT_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Định dạng '{ext or 'không xác định'}' chưa được hỗ trợ. Chỉ hỗ trợ .pdf, .docx, .txt, .md, .csv, .json, .log.",
        )

    b64 = payload.content_base64.strip()
    if "," in b64 and b64.startswith("data:"):
        b64 = b64.split(",", 1)[1]

    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Dữ liệu tệp mã hóa base64 không hợp lệ.") from exc

    if len(raw) > MAX_FILE_BYTES:
        raise HTTPException(
            status_code=413,
            detail="Tệp vượt quá giới hạn 10 MB.",
        )

    is_scanned_pdf = False
    warning: Optional[str] = None

    try:
        if ext == ".pdf":
            text, is_scanned_pdf, warning = _extract_pdf_text(raw)
        elif ext == ".docx":
            text, warning = _extract_docx_text(raw)
        else:
            text = _extract_plain_text(raw)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning(f"Lỗi khi trích xuất văn bản từ '{filename}': {exc}")
        raise HTTPException(
            status_code=422,
            detail=f"Không thể đọc tệp '{filename}'. Vui lòng kiểm tra lại định dạng tệp.",
        ) from exc

    original_len = len(text)
    truncated = original_len > MAX_EXTRACTED_CHARS
    if truncated:
        text = text[:MAX_EXTRACTED_CHARS]
        extra_warn = f"Nội dung dài ({original_len:,} ký tự), hệ thống chỉ lấy {MAX_EXTRACTED_CHARS:,} ký tự đầu."
        warning = f"{warning} {extra_warn}".strip() if warning else extra_warn

    logger.info(
        f"extract-text | file='{filename}' | type={ext} | chars={len(text)} | "
        f"truncated={truncated} | scanned_pdf={is_scanned_pdf}"
    )
    return ExtractTextResponse(
        filename=filename,
        file_type=ext.lstrip("."),
        text=text,
        char_count=len(text),
        truncated=truncated,
        is_scanned_pdf=is_scanned_pdf,
        warning=warning,
    )
