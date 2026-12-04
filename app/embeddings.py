"""
Lightweight Semantic Concept Embedding Encoder (32-dimensional) for pgvector PoC.

Designed for fast, offline-safe Docker demos without downloading multi-gigabyte
PyTorch/Transformer weights. Maps travel concepts, synonyms, and token hashes
into a normalized 32-dim vector for genuine PostgreSQL pgvector cosine similarity (<=>).
"""

import hashlib
import re
import numpy as np

# 20 domain-specific semantic concept dimensions (synonyms map to the same dimension)
CONCEPT_GROUPS = [
    {"beach", "beachfront", "seaside", "ocean", "oceanfront", "shoreline", "sand", "coast", "coastal", "sea"},
    {"island", "tropical", "lagoon", "lagoons", "coral", "reef", "archipelago", "secluded"},
    {"family", "families", "kids", "children", "spacious", "group"},
    {"quiet", "peaceful", "relaxing", "tranquil", "calm", "retreat", "getaway", "cozy", "serene"},
    {"affordable", "budget", "cheap", "economical", "value", "economy", "inexpensive"},
    {"luxury", "luxurious", "five-star", "5-star", "exclusive", "premium", "vip", "infinity", "villa"},
    {"romantic", "honeymoon", "couples", "sunset", "spa", "wellness", "dining"},
    {"mountain", "highlands", "pine", "cool", "cabin", "lodge", "fireplace", "cold", "baguio"},
    {"city", "urban", "business", "central", "modern", "conference", "executive", "makati", "manila"},
    {"flight", "flights", "airline", "airfare", "airport", "direct", "domestic", "baggage", "boarding"},
    {"hotel", "resort", "accommodation", "room", "rooms", "suites", "stay", "lodging"},
    {"activity", "activities", "tour", "tours", "adventure", "eco-adventure", "guided"},
    {"surfing", "surf", "snorkeling", "kayaking", "diving", "hopping", "turquoise", "water"},
    {"boracay", "caticlan"},
    {"palawan", "nido", "el"},
    {"cebu", "mactan"},
    {"siargao", "cloud"},
    {"wifi", "wi-fi", "shuttle", "transfer", "transfers"},
    {"pool", "swimming"},
    {"seafood", "lunch", "food", "breakfast"},
]

VECTOR_DIM = 32  # 20 semantic concept dims + 12 hashed lexical dims


def encode_text(text: str) -> list[float]:
    """Convert text into an L2-normalized 32-dimensional float vector."""
    tokens = re.findall(r"[a-z0-9\-]+", text.lower())
    vec = np.zeros(VECTOR_DIM, dtype=np.float32)

    # 1. Semantic concept activation (dims 0..19)
    for token in tokens:
        for idx, concept_words in enumerate(CONCEPT_GROUPS):
            if token in concept_words:
                vec[idx] += 2.0

    # 2. Hashed lexical fallback (dims 20..31) for exact destination/word nuance
    for token in tokens:
        digest = int(hashlib.md5(token.encode("utf-8")).hexdigest(), 16)
        bucket = 20 + (digest % 12)
        vec[bucket] += 0.5

    norm = np.linalg.norm(vec)
    if norm > 0:
        vec = vec / norm

    return [round(float(x), 6) for x in vec]


def to_pgvector_literal(vec: list[float]) -> str:
    """Format a Python float list as a PostgreSQL pgvector literal string."""
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
