"""Offline code embedding model for LlamaIndex vector retrieval.

This module implements a deterministic feature-hashing embedding over code
tokens. It runs locally in milliseconds and never downloads models.
"""

from __future__ import annotations

import hashlib
import math
import re

from llama_index.core.embeddings import BaseEmbedding


WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+")
CAMEL_SPLIT_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "import", "def", "return",
    "const", "let", "var", "function", "if", "else", "in", "of", "to", "a", "an",
    "is", "it", "as", "or", "not", "self", "cls", "True", "False", "None", "true",
    "false", "null", "None", "undefined", "new", "class",
}


class CodeHashEmbedding(BaseEmbedding):
    """Deterministic 384-dimensional code token hashing embedder."""

    dim: int = 384

    @classmethod
    def class_name(cls) -> str:
        """Return class name for serialization."""
        return "CodeHashEmbedding"

    def _embed_text(self, text: str) -> list[float]:
        """Compute L2-normalized feature-hashing vector for text."""
        vec = [0.0] * self.dim
        tokens = WORD_RE.findall(text)
        features: list[str] = []
        for tok in tokens:
            if tok in STOPWORDS or len(tok) <= 1:
                continue
            lower = tok.lower()
            features.append(lower)
            # Add subtokens from snake_case and camelCase identifiers.
            for part in lower.split("_"):
                if len(part) > 2 and part not in STOPWORDS:
                    features.append(part)
            for part in CAMEL_SPLIT_RE.split(tok):
                pl = part.lower()
                if len(pl) > 2 and pl not in STOPWORDS and pl != lower:
                    features.append(pl)

        # Add token bigrams for short phrases to disambiguate related terms.
        filtered = [t.lower() for t in tokens if t.lower() not in STOPWORDS and len(t) > 1]
        for a, b in zip(filtered, filtered[1:]):
            features.append(f"{a}__{b}")

        for feat in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            val = int.from_bytes(digest, "little")
            idx = val % self.dim
            sign = 1.0 if (val >> 32) & 1 else -1.0
            vec[idx] += sign

        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0:
            vec = [v / norm for v in vec]
        return vec

    def _get_query_embedding(self, query: str) -> list[float]:
        """Embed a query string."""
        return self._embed_text(query)

    def _get_text_embedding(self, text: str) -> list[float]:
        """Embed a document chunk."""
        return self._embed_text(text)

    async def _aget_query_embedding(self, query: str) -> list[float]:
        """Async wrapper for query embedding."""
        return self._embed_text(query)

    async def _aget_text_embedding(self, text: str) -> list[float]:
        """Async wrapper for document embedding."""
        return self._embed_text(text)
