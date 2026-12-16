import hashlib
import os
import re
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock

import psycopg
from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from . import models
from .documents import extract, split


def db():
    host = os.getenv("DB_HOST", "localhost:55439")
    return psycopg.connect(
        f"postgresql://postgres:localdemo@{host}/postgres",
        row_factory=dict_row,
        connect_timeout=4,
    )


@asynccontextmanager
async def lifespan(app):
    with db() as c:
        c.execute("CREATE EXTENSION IF NOT EXISTS vector")
        c.execute(Path(__file__).with_name("schema.sql").read_text())
    yield


app = FastAPI(title="Atlas • Document search", lifespan=lifespan)


@app.get("/health")
def health():
    with db() as c:
        return c.execute(
            "SELECT 'ok' AS status, vector_dims('[1,2]'::vector) AS dimensions"
        ).fetchone()


@app.post("/documents")
def upload(file: UploadFile):
    data = file.file.read(5000001)
    name = Path(file.filename or "untitled").name[:240]
    parts = list(split(extract(name, data)))
    digest = hashlib.sha256(data).hexdigest()
    with db() as c:
        row = c.execute(
            "INSERT INTO documents(name,digest,encoder) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
            (name, digest, models.encoder),
        ).fetchone()
        if not row:
            return c.execute(
                "SELECT id FROM documents WHERE digest=%s AND encoder=%s",
                (digest, models.encoder),
            ).fetchone()
        vectors = models.embed([s for _, s in parts])
        with c.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO chunks(doc,page,body,embedding) VALUES (%s,%s,%s,%s::vector)",
                [
                    (row["id"], p, s, v)
                    for (p, s), v in zip(parts, vectors, strict=True)
                ],
            )
        return row


@app.get("/documents")
def documents():
    with db() as c:
        return c.execute(
            "SELECT id,name FROM documents WHERE encoder=%s ORDER BY id DESC",
            (models.encoder,),
        ).fetchall()


@app.delete("/documents/{doc}")
def delete(doc: int):
    with db() as c:
        if not c.execute("DELETE FROM documents WHERE id=%s", (doc,)).rowcount:
            raise HTTPException(404)
        return {"deleted": doc}


class Query(BaseModel):
    question: str = Field(min_length=1, max_length=600, pattern=r"\S")
    doc: int | None = None
    hybrid: bool = False


@app.post("/search")
def search(q: Query):
    vector = models.embed([q.question])[0]
    with db() as c:
        return c.execute(
            """
        WITH candidates AS MATERIALIZED (
          SELECT chunks.id,doc,name,page,body,embedding FROM chunks JOIN documents ON documents.id=doc
          WHERE encoder=%s AND (%s::int IS NULL OR doc=%s)
        ), scores AS (
          SELECT id,doc,name,page,body,1-(embedding <=> %s::vector) similarity,
          ts_rank_cd(to_tsvector('simple',body),plainto_tsquery('simple',%s)) lexical
          FROM candidates
        )
        SELECT *, similarity + CASE WHEN %s THEN least(lexical,0.25) ELSE 0 END score
        FROM scores ORDER BY score DESC,id LIMIT 5
        """,
            (models.encoder, q.doc, q.doc, vector, q.question, q.hybrid),
        ).fetchall()


@app.post("/ask")
def ask(q: Query):
    start = time.monotonic()
    hits = [h for h in search(q) if h["score"] >= 0.32][:3]
    answer, usage = (
        models.answer(q.question, hits)
        if hits
        else ("Недостаточно информации в документах.", {})
    )
    # Require direct textual support for short factual replies.
    words = re.findall(r"\w+", answer.casefold())
    if hits and len(words) <= 6:
        evidence = set(re.findall(r"\w+", " ".join(h["body"] for h in hits).casefold()))
        meaningful = {w for w in words if len(w) >= 4 or w.isdigit()}
        numbers = {w for w in words if w.isdigit()}
        if not numbers <= evidence or not (meaningful or set(words)) & evidence:
            answer = "Недостаточно информации в документах."
    return {
        "answer": answer,
        "sources": hits,
        "usage": usage,
        "model": models.model,
        "elapsed_ms": round((time.monotonic() - start) * 1000),
    }


@app.get("/")
def home():
    return FileResponse(Path(__file__).with_name("index.html"))


requests = deque()
lock = Lock()


@app.middleware("http")
async def throttle(request, call_next):
    if request.method == "POST":
        if int(request.headers.get("content-length", 0)) > 5100000:
            return JSONResponse({"detail": "File too large"}, 413)
        with lock:
            now = time.monotonic()
            while requests and requests[0] < now - 60:
                requests.popleft()
            if len(requests) >= 60:
                return JSONResponse({"detail": "Try again in one minute"}, 429)
            requests.append(now)
    return await call_next(request)
