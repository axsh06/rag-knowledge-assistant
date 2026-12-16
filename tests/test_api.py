import secrets

from fastapi.testclient import TestClient

from app.main import app


def register(client):
    creds = {"login": secrets.token_hex(6), "password": secrets.token_hex(10)}
    assert client.post("/auth/register", json=creds).is_success
    return creds


def test_health():
    with TestClient(app) as client:
        register(client)
        assert client.get("/health").json()["status"] == "ok"


def test_upload(monkeypatch):
    from io import BytesIO

    from reportlab.pdfgen.canvas import Canvas

    from app import models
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
        register(client)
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


def test_search_and_abstention(monkeypatch):
    from app import models

    monkeypatch.setattr(models, "encoder", "test-search")
    monkeypatch.setattr(
        models,
        "embed",
        lambda texts: ["[0,1]" if s == "unknown" else "[1,0]" for s in texts],
    )
    monkeypatch.setattr(
        models,
        "answer",
        lambda q, h, lang: ("example" if q == "example" else "England", {}),
    )
    with TestClient(app) as client:
        register(client)
        doc = client.post(
            "/documents", files={"file": ("manual.txt", b"example text")}
        ).json()["id"]
        try:
            response = client.post(
                "/ask", json={"question": "Какая столица Австралии?", "doc": doc}
            ).json()
            assert "Недостаточно" in response["answer"]
            for hybrid in [True, False]:
                result = client.post(
                    "/ask", json={"question": "example", "doc": doc, "hybrid": hybrid}
                ).json()
                assert result["sources"][0]["body"] == "example text"
                assert result["answer"] == "example"
            assert (
                client.post("/ask", json={"question": "unknown", "doc": doc}).json()[
                    "sources"
                ]
                == []
            )
            assert (
                client.post("/search", json={"question": "example", "doc": -1}).json()
                == []
            )
        finally:
            client.delete(f"/documents/{doc}")


def test_private_workspaces(monkeypatch):
    from app import models

    monkeypatch.setattr(models, "embed", lambda texts: ["[1,0]"] * len(texts))
    monkeypatch.setattr(
        models, "answer", lambda q, h, lang: ("private", {"total_tokens": 17})
    )
    with TestClient(app) as c:
        assert c.get("/documents").status_code == 401
        first = register(c)
        files = {"file": ("private.txt", b"private")}
        doc = c.post("/documents", files=files).json()["id"]
        thread = c.post("/ask", json={"question": "private"}).json()["thread"]
        assert c.get("/profile").json()["tokens"] == 17
        c.delete("/session")
        assert c.get("/history").status_code == 401
        register(c)
        assert c.get("/history").json() == c.get("/documents").json() == []
        assert c.post("/search", json={"question": "private", "doc": doc}).json() == []
        assert c.delete(f"/documents/{doc}").status_code == 404
        assert c.post("/documents", files=files).json()["id"] != doc
        c.delete("/history/" + thread)
        assert (
            c.post(
                "/auth/login", json={**first, "password": "wrong-password"}
            ).status_code
            == 401
        )
        assert c.post("/auth/login", json=first).is_success
        assert c.get("/history").json()[0]["thread"] == thread
        c.delete("/history/" + thread)
        assert c.get("/history").json() == []


def test_multilingual_history(monkeypatch):
    from app import models

    monkeypatch.setattr(models, "embed", lambda texts: ["[1,0]"] * len(texts))
    monkeypatch.setattr(
        models,
        "answer",
        lambda q, h, lang: ("Insufficient evidence", {"total_tokens": 10}),
    )
    with TestClient(app) as c:
        register(c)
        c.post("/documents", files={"file": ("test.txt", b"Hello")})
        thread = None
        for lang, prefix in [
            ("ru", "Недостаточно"),
            ("kk", "Құжаттарда"),
            ("en", "Insufficient"),
        ]:
            a = c.post(
                "/ask", json={"lang": lang, "question": "test", "thread": thread}
            ).json()
            assert a["answer"].startswith(prefix)
            thread = a["thread"]
        profile = c.get("/profile").json()
        assert (profile["chats"], profile["questions"], profile["tokens"]) == (1, 3, 30)
        assert (
            c.post("/ask", json={"lang": "xx", "question": "test"}).status_code == 422
        )
        assert (
            c.post(
                "/ask",
                json={"question": "test"},
                headers={"Sec-Fetch-Site": "cross-site"},
            ).status_code
            == 403
        )


def test_demo_limits(monkeypatch):
    monkeypatch.setenv("PUBLIC", "1")
    with TestClient(app, base_url="https://testserver") as c:
        register(c)
        for name, data in [("test.pdf", b"pdf"), ("test.md", b"x" * 16001)]:
            assert c.post("/documents", files={"file": (name, data)}).status_code == 413
