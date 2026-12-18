"""
Cấu hình hệ thống - Load biến môi trường và validation.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env file
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# ── HuggingFace Cache Storage (Tự động chuyển relative path thành absolute path) ──
_hf_home_val = os.getenv("HF_HOME", "data/hf_cache")
_hf_home_path = Path(_hf_home_val)
if not _hf_home_path.is_absolute():
    _hf_home_path = (BASE_DIR / _hf_home_path).resolve()
os.environ["HF_HOME"] = str(_hf_home_path)
HF_HOME = _hf_home_path



# ── LLM API Configuration (LM Studio - fallback) ─────────────────
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "http://localhost:1234/v1")
LLM_API_KEY = os.getenv("LLM_API_KEY", "lm-studio")
LLM_MODEL_NAME = os.getenv("LLM_MODEL_NAME", "meta-llama-3.1-8b-instruct")

# ── Ollama Local LLM Configuration ────────────────────────────────
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
OLLAMA_MODEL_NAME = os.getenv("OLLAMA_MODEL_NAME", "qwen3.5:4b")
OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "8192"))
DEFAULT_LLM_BACKEND = os.getenv("DEFAULT_LLM_BACKEND", "ollama").lower()

# ── Gemini API Configuration ──────────────────────────────────────
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
GEMINI_EVOL_TEMPERATURE = float(os.getenv("GEMINI_EVOL_TEMPERATURE", "1.0"))
GEMINI_ANSWER_TEMPERATURE = float(os.getenv("GEMINI_ANSWER_TEMPERATURE", "0.2"))
GEMINI_MAX_RETRIES = int(os.getenv("GEMINI_MAX_RETRIES", "3"))

# ── Temperature Strategy ───────────────────────────────────────────
EVOL_TEMPERATURE = float(os.getenv("EVOL_TEMPERATURE", "0.85"))
ANSWER_TEMPERATURE = float(os.getenv("ANSWER_TEMPERATURE", "0.1"))

# ── Generation Parameters ─────────────────────────────────────────
MAX_TOKENS = int(os.getenv("MAX_TOKENS", "2048"))
TOP_P = float(os.getenv("TOP_P", "0.9"))
CONTEXT_LENGTH = int(os.getenv("CONTEXT_LENGTH", "8192"))

# ── HuggingFace Dataset ───────────────────────────────────────────
HF_DATASET_NAME = os.getenv("HF_DATASET_NAME", "th1nhng0/vietnamese-legal-documents")

# ── Pipeline Settings ─────────────────────────────────────────────
MAX_SEEDS = int(os.getenv("MAX_SEEDS", "0"))  # 0 = xử lý tất cả
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "3"))
SIMILARITY_THRESHOLD = float(os.getenv("SIMILARITY_THRESHOLD", "0.95"))
BATCH_SIZE = int(os.getenv("BATCH_SIZE", "10"))

# ── Output Paths ──────────────────────────────────────────────────────────────
# data/rag/ — Dữ liệu cho RAG Database pipeline
RAW_DATA_DIR       = BASE_DIR / os.getenv("RAW_DATA_DIR",       "data/rag/raw")
PROCESSED_DATA_DIR = BASE_DIR / os.getenv("PROCESSED_DATA_DIR", "data/rag/processed")
INDEXES_DIR        = BASE_DIR / os.getenv("INDEXES_DIR",        "data/rag/indexes")

# data/evol_instruct/ — Dữ liệu cho Evol-Instruct pipeline
SEEDS_DIR  = BASE_DIR / os.getenv("SEEDS_DIR",  "data/evol_instruct/seeds")
OUTPUT_DIR = BASE_DIR / os.getenv("OUTPUT_DIR", "data/evol_instruct/output")

LOG_DIR = BASE_DIR / "logs"

# ── Vector DB Config (Qdrant Local/Cloud hoặc Pinecone Cloud) ────
VECTOR_DB_TYPE = os.getenv("VECTOR_DB_TYPE", "qdrant").lower()  # "qdrant" hoặc "pinecone"
QDRANT_URL = os.getenv("QDRANT_URL", "").strip().strip('"').strip("'")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY", "").strip().strip('"').strip("'")
if QDRANT_API_KEY.startswith("teyJ"):
    QDRANT_API_KEY = QDRANT_API_KEY[1:]
QDRANT_HOST = os.getenv("QDRANT_HOST", "localhost")
QDRANT_PORT = int(os.getenv("QDRANT_PORT", "6333"))
QDRANT_COLLECTION_NAME = os.getenv("QDRANT_COLLECTION_NAME", "legal-rag-vi")

# ── Pinecone Config ───────────────────────────────────────────────
PINECONE_API_KEY = os.getenv("PINECONE_API_KEY", "")
PINECONE_ENVIRONMENT = os.getenv("PINECONE_ENVIRONMENT", "us-east-1-aws")
PINECONE_INDEX_NAME = os.getenv("PINECONE_INDEX_NAME", "legal-rag-vi")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "bkai-foundation-models/vietnamese-bi-encoder")
EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "768"))

# ── Neo4j Config ──────────────────────────────────────────────────
NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "password")

# ── Logging ───────────────────────────────────────────────────────
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_FILE = os.getenv("LOG_FILE", "logs/pipeline.log")

# ── LLM Stop Tokens ──────────────────────────────────────────────
STOP_TOKENS = ["<|eot_id|>"]


def ensure_directories():
    """Tạo tất cả thư mục cần thiết nếu chưa tồn tại."""
    for directory in [
        RAW_DATA_DIR, PROCESSED_DATA_DIR, INDEXES_DIR,  # RAG
        SEEDS_DIR, OUTPUT_DIR,                           # Evol-Instruct
        LOG_DIR, HF_HOME
    ]:
        directory.mkdir(parents=True, exist_ok=True)



def validate_config():
    """Kiểm tra tính hợp lệ của cấu hình."""
    errors = []

    if not LLM_BASE_URL:
        errors.append("LLM_BASE_URL không được để trống")

    if EVOL_TEMPERATURE < 0 or EVOL_TEMPERATURE > 2:
        errors.append(f"EVOL_TEMPERATURE ({EVOL_TEMPERATURE}) phải trong khoảng [0, 2]")

    if ANSWER_TEMPERATURE < 0 or ANSWER_TEMPERATURE > 2:
        errors.append(f"ANSWER_TEMPERATURE ({ANSWER_TEMPERATURE}) phải trong khoảng [0, 2]")

    if MAX_TOKENS < 256:
        errors.append(f"MAX_TOKENS ({MAX_TOKENS}) quá nhỏ, khuyến nghị >= 256")

    if SIMILARITY_THRESHOLD < 0 or SIMILARITY_THRESHOLD > 1:
        errors.append(f"SIMILARITY_THRESHOLD ({SIMILARITY_THRESHOLD}) phải trong khoảng [0, 1]")

    if errors:
        raise ValueError("Lỗi cấu hình:\n" + "\n".join(f"  - {e}" for e in errors))

    return True
