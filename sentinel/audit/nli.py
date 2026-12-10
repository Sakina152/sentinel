"""Natural Language Inference (NLI): does a source text support a sentence?

An NLI model reads two texts, a PREMISE (here: a source chunk) and a
HYPOTHESIS (here: one sentence of the model's answer), and gives three
probabilities that add up to 1:

  entailment     the premise says this (supported)
  contradiction  the premise says the opposite
  neutral        the premise doesn't say (not mentioned)

Model: cross-encoder/nli-deberta-v3-xsmall (Apache-2.0, 22M params), int8-quantized
ONNX. scripts/export_nli.py builds the files into models/nli/. At runtime we only
need onnxruntime + the `tokenizers` library: no PyTorch, so the server stays small.

The label order is read from the model's config.json, never hard-coded:
getting it wrong would silently swap "supported" and "contradicted".
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, Sequence

import numpy as np

DEFAULT_MODEL_DIR = Path(__file__).resolve().parents[2] / "models" / "nli"
LABELS = ("entailment", "contradiction", "neutral")


@dataclass(frozen=True)
class NLIScores:
    entailment: float
    contradiction: float
    neutral: float

    @property
    def label(self) -> str:
        return max(LABELS, key=lambda k: getattr(self, k))


class NLIModel(Protocol):
    max_tokens: int

    def predict_batch(self, pairs: Sequence[tuple[str, str]]) -> list[NLIScores]:
        """pairs = [(premise, hypothesis), ...]"""
        ...

    def count_tokens(self, text: str) -> int: ...


def _softmax(logits: np.ndarray) -> np.ndarray:
    z = logits - logits.max(axis=-1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=-1, keepdims=True)


def read_label_order(config_path: Path) -> dict[int, str]:
    """{logit index: our label name} from the model's config.json."""
    id2label = json.loads(config_path.read_text(encoding="utf-8"))["id2label"]
    order = {int(i): name.lower() for i, name in id2label.items()}
    if sorted(order.values()) != sorted(LABELS):
        raise ValueError(f"unexpected NLI labels in {config_path}: {order}")
    return order


class OnnxNLIModel:
    """Runs the NLI cross-encoder with onnxruntime on CPU."""

    max_tokens = 512

    def __init__(self, model_dir: Path = DEFAULT_MODEL_DIR, model_file: str = "model_int8.onnx",
                 batch_size: int = 16, threads: int | None = None, low_memory: bool = False) -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        path = model_dir / model_file
        if not path.exists():
            raise FileNotFoundError(f"{path} not found. Run: .venv/Scripts/python scripts/export_nli.py")
        opts = ort.SessionOptions()
        if threads:
            opts.intra_op_num_threads = threads
        if low_memory:  # no pre-allocated memory arena: less RAM on small hosts, slightly slower
            opts.enable_cpu_mem_arena = False
        self._session = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])
        self._input_names = {i.name for i in self._session.get_inputs()}
        self._label_at = read_label_order(model_dir / "config.json")
        self._tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        # Pairs that are too long lose words from the PREMISE, never from the sentence
        # being checked. (GroundingChecker splits long sources first, so this is a backstop.)
        self._tokenizer.enable_truncation(max_length=self.max_tokens, strategy="only_first")
        self._tokenizer.enable_padding(pad_id=self._tokenizer.token_to_id("[PAD]") or 0)
        self._batch_size = batch_size
        self.model_file = model_file

    def count_tokens(self, text: str) -> int:
        return len(self._tokenizer.encode(text, add_special_tokens=False).ids)

    def predict_batch(self, pairs: Sequence[tuple[str, str]]) -> list[NLIScores]:
        # A batch is padded to its longest pair, so batch similar lengths together
        # (sort by length), then put the results back in the caller's order.
        order = sorted(range(len(pairs)), key=lambda i: len(pairs[i][0]) + len(pairs[i][1]))
        results: list[NLIScores | None] = [None] * len(pairs)
        for start in range(0, len(order), self._batch_size):
            idx = order[start:start + self._batch_size]
            for i, s in zip(idx, self._run([pairs[i] for i in idx])):
                results[i] = s
        return results  # type: ignore[return-value]

    def _run(self, batch: Sequence[tuple[str, str]]) -> list[NLIScores]:
        out: list[NLIScores] = []
        if batch:
            encs = self._tokenizer.encode_batch([(p, h) for p, h in batch])
            feeds = {
                "input_ids": np.array([e.ids for e in encs], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in encs], dtype=np.int64),
            }
            if "token_type_ids" in self._input_names:
                feeds["token_type_ids"] = np.array([e.type_ids for e in encs], dtype=np.int64)
            probs = _softmax(self._session.run(["logits"], feeds)[0])
            for row in probs:
                by_name = {self._label_at[i]: float(p) for i, p in enumerate(row)}
                out.append(NLIScores(**by_name))
        return out
