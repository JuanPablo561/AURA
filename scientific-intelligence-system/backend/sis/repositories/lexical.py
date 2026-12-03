"""Lexical scorer of the in-memory repository (BM25 over word tokens).

This is the development fallback. The PostgreSQL repository ranks with its own full-text
search (English stemming, cover-density ranking), so the two do NOT produce identical
orderings; both are measured separately in docs/evaluation/RETRIEVAL_BASELINE.md.

Deterministic: same corpus and query always give the same ranking.
"""

import math
import re
from collections import Counter
from collections.abc import Sequence

_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)
_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "been", "but", "by", "can", "could", "did", "do",
    "does", "for", "from", "had", "has", "have", "how", "if", "in", "into", "is", "it", "its",
    "may", "might", "of", "on", "or", "such", "than", "that", "the", "their", "then", "there",
    "these", "they", "this", "those", "to", "was", "were", "what", "when", "where", "which",
    "while", "who", "why", "will", "with", "would",
})
_K1, _B = 1.2, 0.75


def tokens(text: str) -> list[str]:
    """Lower-cased word tokens without stopwords, with a plural "s" removed. Much cruder
    than a stemmer: "printing" and "printed" stay different words."""
    found = []
    for token in _TOKEN.findall(text.lower()):
        if token in _STOPWORDS:
            continue
        if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
            token = token[:-1]
        found.append(token)
    return found


def bm25_scores(query: str, texts: Sequence[str]) -> list[float]:
    """BM25 score of each text for the query, squashed to [0, 1) as s / (s + 1). Texts
    sharing no term with the query score exactly 0."""
    terms = set(tokens(query))
    if not terms or not texts:
        return [0.0] * len(texts)
    tokenised = [tokens(text) for text in texts]
    average = sum(len(t) for t in tokenised) / len(tokenised) or 1.0
    containing = Counter(term for t in tokenised for term in terms & set(t))
    scores = []
    for document in tokenised:
        counts = Counter(document)
        score = 0.0
        for term in terms:
            frequency = counts.get(term, 0)
            if not frequency:
                continue
            idf = math.log(1 + (len(texts) - containing[term] + 0.5) / (containing[term] + 0.5))
            length_norm = 1 - _B + _B * len(document) / average
            score += idf * frequency * (_K1 + 1) / (frequency + _K1 * length_norm)
        scores.append(score / (score + 1))
    return scores
