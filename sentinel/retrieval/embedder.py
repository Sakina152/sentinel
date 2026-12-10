"""Text embedding models behind one small interface."""

from __future__ import annotations

from typing import Protocol, Sequence


class Embedder(Protocol):
    model_name: str
    dim: int

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class FastEmbedEmbedder:
    """BAAI/bge-small-en-v1.5 run locally through ONNX Runtime (no PyTorch).

    bge models are trained with an instruction prefix for search queries but
    not for passages. fastembed's query_embed/passage_embed apply that
    correctly. Mixing them up quietly lowers retrieval quality.
    """

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5", dim: int = 384,
                 threads: int | None = None, low_memory: bool = False) -> None:
        from fastembed import TextEmbedding

        extra = {"enable_cpu_mem_arena": False} if low_memory else {}
        self._model = TextEmbedding(model_name=model_name, threads=threads or None, **extra)
        self.model_name = model_name
        self.dim = dim

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [vec.tolist() for vec in self._model.passage_embed(list(texts))]

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self._model.query_embed(text))).tolist()
