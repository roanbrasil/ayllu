"""Rank short descriptions locally without embedding artifact contents."""

import math
import os
import re
import sqlite3

import httpx


def _embed(texts, model):
    with httpx.Client(trust_env=False, timeout=10) as client:
        return (
            client.post(
                "http://127.0.0.1:11434/api/embed",
                json={"model": model, "input": texts},
            )
            .raise_for_status()
            .json()["embeddings"]
        )


def _unit(vector, width):
    if (
        not isinstance(vector, list)
        or not width
        or len(vector) != width
        or any(type(v) not in (int, float) or not math.isfinite(v) for v in vector)
    ):
        raise ValueError("Invalid embedding")
    norm = math.hypot(*vector)
    if not norm or not math.isfinite(norm):
        raise ValueError("Invalid magnitude")
    return [v / norm for v in vector]


def similarity(query, descriptions, scope=None):
    if not descriptions or not query.strip():
        return [], "keywords"
    texts = [query[:1500], *(s[:1500] for s in descriptions)]
    model = os.getenv("AYLLU_EMBED", "bge-m3")
    if model != "off":
        try:
            if scope:
                from ayllu_core.collaboration.vector_cache import (
                    vectors as cache_vectors,
                )
                from ayllu_core.runtime.team import STATE

                try:
                    vectors = cache_vectors(
                        STATE / "embeddings.db", scope, model, texts, _embed, _unit
                    )
                except sqlite3.Error:
                    vectors = _embed(texts, model)
            else:
                vectors = _embed(texts, model)
            if not isinstance(vectors, list) or len(vectors) != len(texts):
                raise ValueError("Incomplete embedding batch")
            q, *rest = [_unit(v, len(vectors[0])) for v in vectors]
            return [sum(x * y for x, y in zip(q, v)) for v in rest], "embedding"
        except (httpx.HTTPError, ValueError, KeyError, TypeError, OverflowError):
            pass
    terms = [set(re.findall(r"\w+", s.casefold())) for s in texts]
    return [
        len(t & terms[0]) / max(1, len(t | terms[0])) for t in terms[1:]
    ], "keywords"


def rank_verified(rows, query, scope=None):
    scores, method = similarity(query, [row["goal"] for row in rows], scope)
    ranked = sorted(zip(scores, rows), key=lambda pair: pair[0], reverse=True)
    return [
        dict(row, score=round(score, 4), method=method)
        for score, row in ranked
        if score > 0
    ][:10]
