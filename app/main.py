import os
from contextlib import asynccontextmanager
import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI

def db():
    host=os.getenv('DB_HOST','localhost:55439')
    return psycopg.connect(f'postgresql://postgres:localdemo@{host}/postgres',row_factory=dict_row,connect_timeout=4)

@asynccontextmanager
async def lifespan(app):
    with db() as c:
        c.execute("CREATE EXTENSION IF NOT EXISTS vector")
    yield

app=FastAPI(title="Atlas • Document search",lifespan=lifespan)

@app.get('/health')
def health():
    with db() as c:
        return c.execute("SELECT 'ok' AS status, vector_dims('[1,2]'::vector) AS dimensions").fetchone()
