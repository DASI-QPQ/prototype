"""Véc-tơ cho kênh “mô tả” (C3, C4).

Feature hashing trên n-gram ký tự và từ (không dấu), 256 chiều: chạy offline, xác định, xử lý được tiếng Việt lẫn tiếng
Anh ở mức hình thái. Mỗi véc-tơ lưu kèm tên cách tính (ArtifactIndex.embedding_model).
"""
from __future__ import annotations

import hashlib
import math

from ..core import strip_accents, tokenize

HASH_DIM = 256


def _h(s: str) -> int:
    return int.from_bytes(hashlib.blake2b(s.encode(), digest_size=8).digest(), "little")


def model_name() -> str:
    return f"hash-{HASH_DIM}"


def embed(text: str) -> list[float]:
    vec = [0.0] * HASH_DIM
    for tok in tokenize(text):
        h = _h("w:" + tok)
        vec[h % HASH_DIM] += 1.0 if (h >> 40) & 1 else -1.0
    flat = " " + strip_accents((text or "").lower()) + " "
    for i in range(len(flat) - 2):
        g = flat[i:i + 3]
        if g.strip():
            h = _h("c:" + g)
            vec[h % HASH_DIM] += 0.3 if (h >> 40) & 1 else -0.3
    n = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / n for v in vec]
