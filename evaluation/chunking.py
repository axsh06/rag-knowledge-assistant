"""Compare passage size and exact phrase reranking on the same flat text."""

import json
import math

from app.documents import split
from app.models import embed

from .benchmark import cases


def vectors(items):
    for raw in embed(items):
        v = json.loads(raw)
        norm = math.hypot(*v)
        yield [x / norm for x in v]


facts = [n + " " + f + "." for n, f, _, _ in cases]
pages = [" ".join(facts)]
questions = [
    q for n, _, alias, _ in cases for q in [n, alias, "Tell me about " + n.lower()]
]
queries = list(vectors(questions))
for size in (100, 200, 500):
    parts = [s for _, s in split(pages, size, 45)]
    embeddings = list(vectors(parts))
    for rerank in (False, True):
        correct = 0
        for i, v in enumerate(queries):
            scores = [sum(a * b for a, b in zip(v, w)) for w in embeddings]
            top = sorted(range(len(parts)), key=scores.__getitem__, reverse=True)[:3]
            if rerank:
                top.sort(
                    key=lambda j: questions[i].lower() in parts[j].lower(), reverse=True
                )
            correct += facts[i // 3] in parts[top[0]]
        print(
            f"{size} chars, {len(parts)} chunks, phrase rerank={rerank}, full fact in first hit: {correct}/30"
        )
