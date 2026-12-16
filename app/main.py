import hashlib
import os
import re
import secrets
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from uuid import UUID, uuid4

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from . import models
from .documents import extract, split


def db():
    host = os.getenv("DB_HOST", "localhost:55439")
    password = os.getenv("DB_PASSWORD", "localdemo")
    return psycopg.connect(
        f"postgresql://postgres:{password}@{host}/postgres",
        row_factory=dict_row,
        connect_timeout=4,
    )


@asynccontextmanager
async def lifespan(app):
    with db() as c:
        c.execute("CREATE EXTENSION IF NOT EXISTS vector")
        c.execute(Path(__file__).with_name("schema.sql").read_text())
    yield


app = FastAPI(title="Atlas • Document search", version="2.0", lifespan=lifespan)


@app.get("/health")
def health():
    with db() as c:
        return c.execute(
            "SELECT 'ok' AS status, vector_dims('[1,2]'::vector) AS dimensions"
        ).fetchone()


class Credentials(BaseModel):
    login: str = Field(pattern=r"^[a-zA-Z0-9_.-]{3,40}$")
    password: str = Field(min_length=10, max_length=128)


def digest_token(request):
    return hashlib.sha256(request.cookies.get("atlas", "").encode()).hexdigest()


def user(request: Request):
    with db() as c:
        session = c.execute(
            "SELECT owner FROM sessions WHERE digest=%s AND expires>now()",
            (digest_token(request),),
        ).fetchone()
        if not session:
            raise HTTPException(401, "Sign in")
        return session["owner"]


@app.post("/auth/{action}")
def auth(action: str, data: Credentials, response: Response):
    login = data.login.lower()
    with db() as c:
        account = c.execute(
            "SELECT * FROM accounts WHERE login=%s", (login,)
        ).fetchone()
        salt = account["salt"] if account else secrets.token_bytes(16)
        hashed = hashlib.scrypt(
            data.password.encode(), salt=salt, n=32768, r=8, p=1, maxmem=67108864
        )
        if action == "register":
            account = c.execute(
                "INSERT INTO accounts(login,salt,password_hash) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
                (login, salt, hashed),
            ).fetchone()
            if not account:
                raise HTTPException(409, "Login already taken")
        elif (
            action != "login"
            or not account
            or not secrets.compare_digest(account["password_hash"], hashed)
        ):
            raise HTTPException(401, "Invalid credentials")
        token = secrets.token_urlsafe(32)
        c.execute("DELETE FROM sessions WHERE expires<=now()")
        c.execute(
            "INSERT INTO sessions(digest,owner) VALUES(%s,%s)",
            (hashlib.sha256(token.encode()).hexdigest(), account["id"]),
        )
        response.set_cookie(
            "atlas",
            token,
            max_age=604800,
            httponly=True,
            samesite="strict",
            secure=os.getenv("PUBLIC") == "1",
        )
        return {"login": login}


@app.delete("/session")
def logout(request: Request, response: Response):
    with db() as c:
        c.execute("DELETE FROM sessions WHERE digest=%s", (digest_token(request),))
    response.delete_cookie("atlas")
    return {"ok": True}


@app.get("/profile")
def profile(owner: int = Depends(user)):
    with db() as c:
        return c.execute(
            """SELECT login, count(t.id) questions,
        coalesce(sum((result->'usage'->>'total_tokens')::int),0) tokens,
        coalesce(round(avg((result->>'elapsed_ms')::int)),0) latency,
        count(distinct thread) chats FROM accounts a LEFT JOIN turns t ON t.owner=a.id
        WHERE a.id=%s GROUP BY login""",
            (owner,),
        ).fetchone()


@app.get("/history")
def history(owner: int = Depends(user)):
    with db() as c:
        return c.execute(
            "SELECT thread,question,result,created FROM turns WHERE owner=%s ORDER BY id",
            (owner,),
        ).fetchall()


@app.delete("/history/{thread}")
def forget(thread: UUID, owner: int = Depends(user)):
    with db() as c:
        c.execute("DELETE FROM turns WHERE owner=%s AND thread=%s", (owner, thread))
    return {"ok": True}


@app.post("/documents")
def upload(file: UploadFile, owner: int = Depends(user)):
    data = file.file.read(5000001)
    name = Path(file.filename or "untitled").name[:240]
    if os.getenv("PUBLIC") == "1" and (
        len(data) > 16000 or not name.lower().endswith((".txt", ".md"))
    ):
        raise HTTPException(413, "Public demo accepts TXT or MD up to 16 KB")
    parts = list(split(extract(name, data)))
    digest = hashlib.sha256(data).hexdigest()
    with db() as c:
        row = c.execute(
            "INSERT INTO documents(name,digest,encoder,owner) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
            (name, digest, models.encoder, owner),
        ).fetchone()
        if not row:
            return c.execute(
                "SELECT id FROM documents WHERE digest=%s AND encoder=%s AND owner=%s",
                (digest, models.encoder, owner),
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
def documents(owner: int = Depends(user)):
    with db() as c:
        return c.execute(
            "SELECT id,name FROM documents WHERE encoder=%s AND owner=%s ORDER BY id DESC",
            (models.encoder, owner),
        ).fetchall()


@app.delete("/documents/{doc}")
def delete(doc: int, owner: int = Depends(user)):
    with db() as c:
        if not c.execute(
            "DELETE FROM documents WHERE id=%s AND owner=%s", (doc, owner)
        ).rowcount:
            raise HTTPException(404)
        return {"deleted": doc}


class Query(BaseModel):
    question: str = Field(min_length=1, max_length=600, pattern=r"\S")
    doc: int | None = None
    thread: UUID | None = None
    lang: str = Field(default="ru", pattern="^(ru|kk|en)$")
    hybrid: bool = False


@app.post("/search")
def search(q: Query, owner: int = Depends(user)):
    vector = models.embed([q.question])[0]
    with db() as c:
        return c.execute(
            """
        WITH candidates AS MATERIALIZED (
          SELECT chunks.id,doc,name,page,body,embedding FROM chunks JOIN documents ON documents.id=doc
          WHERE encoder=%s AND owner=%s AND (%s::int IS NULL OR doc=%s)
        ), scores AS (
          SELECT id,doc,name,page,body,1-(embedding <=> %s::vector) similarity,
          ts_rank_cd(to_tsvector('simple',body),plainto_tsquery('simple',%s)) lexical
          FROM candidates
        )
        SELECT *, similarity + CASE WHEN %s THEN least(lexical,0.25) ELSE 0 END score
        FROM scores ORDER BY score DESC,id LIMIT 5
        """,
            (models.encoder, owner, q.doc, q.doc, vector, q.question, q.hybrid),
        ).fetchall()


@app.post("/ask")
def ask(q: Query, owner: int = Depends(user)):
    start = time.monotonic()
    hits = [h for h in search(q, owner) if h["score"] >= 0.32][:3]
    answer, usage = (
        models.answer(q.question, hits, q.lang)
        if hits
        else ("Недостаточно информации в документах.", {})
    )
    # Require direct textual support for short factual replies.
    words = re.findall(r"\w+", answer.casefold())
    if hits and len(words) <= 6:
        evidence = set(re.findall(r"\w+", " ".join(h["body"] for h in hits).casefold()))
        meaningful = {w for w in words if len(w) >= 4 or w.isdigit()}
        numbers = {w for w in words if w.isdigit()}
        if not numbers <= evidence or (
            len(words) == 1
            and not (meaningful or set(words)) & evidence
            and any(ord(ch) > 127 for ch in answer)
            == any(ord(ch) > 127 for ch in hits[0]["body"])
        ):
            answer = "Недостаточно информации в документах."
    thread = q.thread or uuid4()
    if answer.startswith("Недостаточно") or answer.lower().startswith(
        "insufficient evidence"
    ):
        answer = {
            "ru": "Недостаточно информации в документах.",
            "en": "Insufficient evidence.",
            "kk": "Құжаттарда ақпарат жеткіліксіз.",
        }[q.lang]
    result = {
        "thread": str(thread),
        "answer": answer,
        "sources": hits,
        "usage": usage,
        "model": models.model,
        "elapsed_ms": round((time.monotonic() - start) * 1000),
    }

    with db() as c:
        c.execute(
            "INSERT INTO turns(owner,thread,question,result) VALUES(%s,%s,%s,%s)",
            (owner, thread, q.question, Jsonb(result)),
        )
    return result


@app.get("/")
def home():
    path = Path(__file__).with_name("index.html")
    if os.getenv("PUBLIC") == "1":
        from fastapi.responses import HTMLResponse

        return HTMLResponse(
            path.read_text()
            .replace(".txt,.pdf,.md", ".txt,.md")
            .replace("PDF, TXT", "TXT (16 KB)")
        )
    return FileResponse(path)


requests = deque()
lock = Lock()


@app.middleware("http")
async def throttle(request, call_next):
    if (
        request.method in ("POST", "DELETE")
        and request.headers.get("sec-fetch-site") == "cross-site"
    ):
        return JSONResponse({"detail": "Cross-site request"}, 403)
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
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response
