"""
Stage 4: Cross-Encoder Re-ranking.

Sau khi RRF fusion, dùng Cross-Encoder để tính độ liên quan sâu
giữa query và từng chunk → chọn Top 5-10 điều khoản chất lượng nhất.

Model: BAAI/bge-reranker-large (đa ngôn ngữ, hỗ trợ tiếng Việt tốt)
Fallback: cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 (nhẹ hơn, nhanh hơn)
"""

import math
from loguru import logger
from typing import List, Dict, Any, Sequence


def compute_flag_reranker_scores(
    flag_reranker: Any,
    pairs: Sequence[Sequence[str]],
    normalize: bool = True,
    batch_size: int = 32,
) -> List[float]:
    """
    Tính điểm cross-encoder cho danh sách cặp [query, passage] bằng `tokenizer.__call__`
    trực tiếp (gộp tokenize + padding trong một bước) để nhanh hơn và tránh cảnh báo
    XLMRobertaTokenizerFast (`encode` rồi `pad`) của FlagReranker.compute_score.
    """
    if not pairs:
        return []

    tokenizer = getattr(flag_reranker, "tokenizer", None)
    model = getattr(flag_reranker, "model", None)
    if tokenizer is None or model is None:
        scores = flag_reranker.compute_score([list(p) for p in pairs], normalize=normalize)
        return [float(scores)] if isinstance(scores, (int, float)) else [float(s) for s in scores]

    import torch

    target_devices = getattr(flag_reranker, "target_devices", None)
    if target_devices:
        device = target_devices[0]
    elif torch.cuda.is_available():
        device = "cuda:0"
    elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        device = "mps"
    else:
        device = "cpu"

    if getattr(flag_reranker, "use_fp16", False) and str(device) != "cpu":
        model.half()
    model.to(device)
    model.eval()

    max_length = int(getattr(flag_reranker, "max_length", 512) or 512)
    bs = int(getattr(flag_reranker, "batch_size", None) or batch_size)
    pair_list = [(p[0], p[1]) for p in pairs]

    raw_scores: List[float] = []
    with torch.no_grad():
        for start in range(0, len(pair_list), bs):
            batch = pair_list[start : start + bs]
            inputs = tokenizer(
                batch,
                padding=True,
                truncation=True,
                max_length=max_length,
                return_tensors="pt",
            )
            inputs = {k: v.to(device) for k, v in inputs.items()}
            logits = model(**inputs, return_dict=True).logits.view(-1).float()
            raw_scores.extend(logits.cpu().numpy().tolist())

    if normalize:
        return [1.0 / (1.0 + math.exp(-float(s))) for s in raw_scores]
    return [float(s) for s in raw_scores]

class CrossEncoderReranker:
    """
    Sử dụng FlagEmbedding (BAAI/bge-reranker) để re-rank kết quả sau RRF.
    Giải quyết vấn đề 'lost in the middle' khi context window lớn.
    """

    def __init__(self, model_name: str = "BAAI/bge-reranker-large"):
        import torch

        if torch.cuda.is_available():
            device = "cuda:0"
        elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            device = "mps"
        else:
            device = "cpu"

        logger.info(f"Loading Cross-Encoder: {model_name} (device={device})")
        try:
            from FlagEmbedding import FlagReranker
            self.reranker = FlagReranker(
                model_name,
                use_fp16=(device.startswith("cuda")),
                devices=[device],
            )
            self.model_name = model_name
            logger.info(f"Cross-Encoder loaded on {device}.")
        except ImportError:
            logger.warning("FlagEmbedding chưa cài. Dùng: pip install FlagEmbedding")
            self.reranker = None
            # Fallback: sentence_transformers CrossEncoder
            try:
                from sentence_transformers import CrossEncoder
                fallback_model = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
                self.reranker = CrossEncoder(fallback_model, device=device)
                self.model_name = fallback_model
                self._use_flag = False
                logger.info(f"Dùng fallback CrossEncoder: {fallback_model} on {device}")
            except Exception as e:
                logger.error(f"Không load được bất kỳ reranker nào: {e}")
                
        self._use_flag = hasattr(self.reranker, 'compute_score')

    def rerank(self, query: str, chunks: List[Dict[str, Any]], top_k: int = 5) -> List[Dict[str, Any]]:
        """
        Re-rank danh sách chunks theo relevance với query.
        Trả về top_k chunks được sắp xếp lại.
        """
        if not self.reranker or not chunks:
            logger.warning("Reranker không khả dụng, giữ nguyên thứ tự RRF.")
            return chunks[:top_k]

        pairs = [[query, chunk.get("content", "")] for chunk in chunks]

        try:
            if self._use_flag:
                # Dùng tokenizer.__call__ trực tiếp thay cho FlagReranker.compute_score (encode + pad)
                scores = compute_flag_reranker_scores(self.reranker, pairs, normalize=True)
            else:
                # sentence_transformers CrossEncoder API
                scores = self.reranker.predict(pairs).tolist()

            # Gán score và sort
            for i, chunk in enumerate(chunks):
                chunk["rerank_score"] = float(scores[i])

            reranked = sorted(chunks, key=lambda x: x.get("rerank_score", 0), reverse=True)
            logger.debug(f"Re-ranked {len(reranked)} → top {top_k}")
            return reranked[:top_k]

        except Exception as e:
            logger.error(f"Re-ranking lỗi: {e}. Fallback về RRF order.")
            return chunks[:top_k]
