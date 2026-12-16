from io import BytesIO
from pathlib import Path

from fastapi import HTTPException
from pypdf import PdfReader


def extract(name, data):
    if len(data) > 5_000_000:
        raise HTTPException(413, "Maximum file size is 5 MB")
    ext = Path(name).suffix.lower()
    if ext not in (".txt", ".md", ".pdf"):
        raise HTTPException(415, "Expected PDF, TXT or Markdown")
    try:
        if ext == ".pdf":
            pdf = PdfReader(BytesIO(data))
            if len(pdf.pages) > 100:
                raise ValueError()
            pages = [p.extract_text() for p in pdf.pages]
        else:
            pages = [data.decode("utf-8-sig")]
        text = "".join(pages)
        if not text.strip() or len(text) > 100000 or "\x00" in text:
            raise ValueError()
        return pages
    except Exception as e:
        raise HTTPException(
            422, "Expected readable text, up to 100 pages and 100,000 characters"
        ) from e


def split(pages, size=500, overlap=70):
    for page, text in enumerate(pages, 1):
        start = 0
        while start < len(text):
            end = min(start + size, len(text))
            if end < len(text):
                boundary = text.rfind(" ", start + size // 2, end)
                if boundary > 0:
                    end = boundary
            if part := text[start:end].strip():
                yield page, part
            if end == len(text):
                break
            start = end - overlap
