"""
Embedding encoder for Tryn-Gate's semantic intent firewall.

Per doc §4.3, the encoder maps a request text to a 1024-dim vector. The real
model is BAAI/bge-m3 served via ONNX Runtime (loaded at startup if the model
file is present). When the model file is absent — offline build, no
HuggingFace access — we fall back to a deterministic SHA-256-based encoder
that gives:

  - same text → same vector (reproducibility)
  - different texts → distinct vectors (cosine-distant)

This is enough to exercise the full LangGraph flow end-to-end without
semantic fidelity. When the real ONNX model is present, it is used instead.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path

import numpy as np

from gate.config import SETTINGS


# Use a fixed seed so the hash encoder is stable across runs.
_HASH_SEED = b"tryn-observed-bge-m3-fallback-v1"


class HashEncoder:
    """Deterministic 1024-dim encoder used when no ONNX model is on disk."""

    def __init__(self, dim: int = SETTINGS.embedding_dim) -> None:
        self.dim = dim

    def encode(self, text: str) -> np.ndarray:
        # Build a stable per-text byte stream by iterating the hash function
        # until we have enough bytes, then derive a 1024-dim vector in [-1, 1].
        out = np.empty(self.dim, dtype=np.float32)
        # 4 bytes per index (int32), need 4*dim bytes.
        n_bytes = self.dim * 4
        # Use SHAKE-128 for variable-length deterministic output.
        shake = hashlib.shake_128()
        shake.update(_HASH_SEED)
        shake.update(text.encode("utf-8"))
        digest = shake.digest(n_bytes)
        # Interpret as int32 little-endian, then normalize to [-1, 1].
        raw = np.frombuffer(digest, dtype=np.int32).astype(np.float32)
        # Range of int32 is [-2^31, 2^31-1]; scale to roughly [-1, 1].
        out[:] = raw / np.float32(2**31)
        # L2-normalize so cosine similarity is well-defined.
        norm = float(np.linalg.norm(out))
        if norm > 0.0:
            out /= norm
        return out


class OnnxEncoder:
    """BAAI/bge-m3 ONNX encoder. Falls back to HashEncoder if model is missing."""

    def __init__(self, model_path: str = SETTINGS.embedding_model_path) -> None:
        self.dim = SETTINGS.embedding_dim
        self._onnx_session = None
        self._fallback = HashEncoder(dim=self.dim)

        model_dir = Path(model_path)
        # HuggingFace snapshot layout: /app/models/hf-bge-m3/onnx/model.onnx
        onnx_candidates = [
            model_dir / "onnx" / "model.onnx",
            model_dir / "model.onnx",
            model_dir / "model_fp16.onnx",
        ]
        onnx_file = next((p for p in onnx_candidates if p.exists()), None)

        if onnx_file is not None:
            try:
                import onnxruntime as ort  # noqa: WPS433 — local import by design
                self._onnx_session = ort.InferenceSession(
                    str(onnx_file),
                    providers=["CPUExecutionProvider"],
                )
                return
            except Exception as exc:  # noqa: BLE001
                # ONNX load failed; stay on hash encoder and log.
                print(f"[encoder] ONNX load failed ({exc!r}); using hash encoder")
                self._onnx_session = None
        else:
            print("[encoder] no ONNX model found; using hash encoder (offline build)")

    @property
    def using_onnx(self) -> bool:
        return self._onnx_session is not None

    def encode(self, text: str) -> np.ndarray:
        if self._onnx_session is None:
            return self._fallback.encode(text)

        # Real ONNX inference path. The bge-m3 model takes input_ids +
        # attention_mask and returns a 1024-dim vector.
        try:
            from transformers import AutoTokenizer  # noqa: WPS433

            tokenizer = AutoTokenizer.from_pretrained(
                str(SETTINGS.embedding_model_path), local_files_only=True
            )
            inputs = tokenizer(
                text,
                return_tensors="np",
                padding=True,
                truncation=True,
                max_length=512,
            )
            outputs = self._onnx_session.run(
                None,
                {
                    "input_ids": inputs["input_ids"].astype(np.int64),
                    "attention_mask": inputs["attention_mask"].astype(np.int64),
                },
            )
            # bge-m3 uses CLS pooling
            vec = outputs[0][:, 0, :].mean(axis=0).astype(np.float32)
        except Exception as exc:  # noqa: BLE001
            # ONNX inference failed; fall back for this call.
            print(f"[encoder] ONNX inference failed ({exc!r}); falling back to hash")
            return self._fallback.encode(text)

        norm = float(np.linalg.norm(vec))
        if norm > 0.0 and not math.isclose(norm, 1.0, abs_tol=1e-3):
            vec = vec / norm
        return vec


# Module-level singleton (lazy-initialized on first use).
_ENCODER: OnnxEncoder | None = None


def get_encoder() -> OnnxEncoder:
    """Lazy-init and return the process-wide encoder."""
    global _ENCODER
    if _ENCODER is None:
        _ENCODER = OnnxEncoder()
    return _ENCODER


def encode(text: str) -> np.ndarray:
    """Encode a single string to a 1024-dim vector."""
    return get_encoder().encode(text)


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine similarity between two L2-normalized vectors."""
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return float(np.dot(a, b) / (na * nb))