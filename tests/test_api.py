from fastapi.testclient import TestClient
from app.main import app


def test_health():
    with TestClient(app) as client:
        assert client.get("/health").json()["status"] == "ok"


def test_upload(monkeypatch):
    from app import models
    from io import BytesIO
    from reportlab.pdfgen.canvas import Canvas
    from app.documents import extract

    buf = BytesIO()
    pdf = Canvas(buf)
    for word in ["One", "Two"]:
        pdf.drawString(60, 600, word)
        pdf.showPage()
    pdf.save()
    assert "Two" in extract("memo.pdf", buf.getvalue())[1]
    monkeypatch.setattr(models, "encoder", "test")
    monkeypatch.setattr(models, "embed", lambda texts: ["[1,0]"] * len(texts))
    with TestClient(app) as client:
        for name, data, status in [
            ("a.exe", b"a", 415),
            ("a.txt", b"", 422),
            ("a.pdf", b"bad", 422),
        ]:
            assert (
                client.post("/documents", files={"file": (name, data)}).status_code
                == status
            )
        files = {"file": ("note.md", b"test note")}
        doc = client.post("/documents", files=files).json()["id"]
        assert client.post("/documents", files=files).json()["id"] == doc
        assert client.delete(f"/documents/{doc}").is_success
