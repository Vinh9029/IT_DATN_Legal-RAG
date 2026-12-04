"""
Compatibility shim — Đã thay thế prompt evolution bằng User Prompt Rewriting
(`src/retrieval/query_rewriter.py`).

Giữ lại class `QueryEvolver` làm alias mỏng để không làm gãy các script đánh giá cũ
(vd: `backend/evol_instruct/scripts/15_eval_routing_on_evolved.py`).
"""

from typing import Any, Dict, Optional
from pathlib import Path

from src.retrieval.query_rewriter import QueryRewriter


class QueryEvolver(QueryRewriter):
    """Deprecated alias cho QueryRewriter (không còn thực hiện evol-prompt)."""

    def evolve(
        self,
        query: str,
        llm_provider: Optional[str] = None,
        llm_model: Optional[str] = None,
    ) -> Dict[str, Any]:
        result = self.rewrite(query, llm_provider=llm_provider, llm_model=llm_model)
        return {
            "evolved_query": result["rewritten_query"],
            "rewritten_query": result["rewritten_query"],
            "original_query": result["original_query"],
            "rewrite_mode": result["rewrite_mode"],
            "specificity": result["specificity"],
            "classifier_mode": result["classifier_mode"],
        }
