import os
from contextlib import asynccontextmanager
import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI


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


from pathlib import Path
import hashlib
from fastapi import UploadFile, HTTPException
from .documents import extract, split
from . import models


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
