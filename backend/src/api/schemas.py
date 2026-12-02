from pydantic import BaseModel
from typing import List, Optional, Dict, Any

class QueryRequest(BaseModel):
    query: str
    top_k: int = 5
    enable_graph: bool = True
    llm_provider: Optional[str] = None   # "lmstudio" | "ollama" | "gemini"
    llm_model: Optional[str] = None      # vd: "qwen3:4b"
    thinking: bool = False
    slash_command: Optional[str] = None  # vd: "/vbpl", "/thuvien", "/websearch"

class RetrievedChunk(BaseModel):
    chunk_id: str
    doc_id: str
    dieu: Optional[str]
    content: str
    score: float
    metadata: Dict[str, Any]

class QueryResponse(BaseModel):
    query: str
    results: List[RetrievedChunk]
    llm_answer: Optional[str] = None
    thinking_content: Optional[str] = None
    model_used: Optional[str] = None
    tool_calls: List[Dict[str, Any]] = []
    time_taken: float
