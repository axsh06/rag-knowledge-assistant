"""Run from repository root with python -m evaluation.benchmark."""

import json
import statistics
import time
from io import BytesIO

from fastapi import UploadFile
from reportlab.pdfgen.canvas import Canvas

from app.main import Query, ask, db, delete, models, search, upload

cases = [
    ("Support desk", "opens at 9 AM", "customer service", "9 AM"),
    ("Library", "closes at 8 PM", "book lending room", "8 PM"),
    ("Annual leave", "lasts 24 days", "paid vacation", "24"),
    ("Travel reimbursement", "requires receipts", "trip expense claim", "receipts"),
    ("Guest WiFi", "expires after 12 hours", "visitor internet access", "12"),
    ("Parking", "costs 5 dollars", "car park", "5"),
    ("Lunch", "starts at noon", "midday meal", "noon"),
    ("Laptop replacement", "occurs every 3 years", "computer renewal", "3"),
    ("Training budget", "is 800 dollars", "learning allowance", "800"),
    ("Remote work", "is allowed on Fridays", "working from home", "Friday"),
]


from contextlib import contextmanager
from uuid import uuid4


@contextmanager
def temporary_account():
    with db() as c:
        owner = c.execute(
            "INSERT INTO accounts(login,salt,password_hash) VALUES(%s,%s,%s) RETURNING id",
            (str(uuid4()), b"", b""),
        ).fetchone()["id"]
    try:
        yield owner
    finally:
        with db() as c:
            c.execute("DELETE FROM accounts WHERE id=%s", (owner,))


def run(owner):
    f = BytesIO()
    pdf = Canvas(f, invariant=True)
    for name, fact, _, _ in cases:
        pdf.drawString(40, 700, name + " " + fact + ".")
        pdf.showPage()
    pdf.save()
    f.seek(0)
    doc = upload(UploadFile(f, filename="benchmark.pdf"), owner)["id"]
    try:
        report = {"encoder": models.encoder, "model": models.model, "questions": 30}
        for hybrid in [False, True]:
            ranks = []
            times = []
            for page, (name, _, alias, _) in enumerate(cases, 1):
                for q in [
                    name,
                    "What is the policy on " + alias + "?",
                    "Tell me about " + name.lower(),
                ]:
                    start = time.monotonic()
                    hits = search(Query(question=q, doc=doc, hybrid=hybrid), owner)
                    times.append(time.monotonic() - start)
                    ranks.append(
                        next((i for i, h in enumerate(hits, 1) if h["page"] == page), 0)
                    )
            report["hybrid" if hybrid else "dense"] = {
                "recall@3": sum(0 < r <= 3 for r in ranks) / 30,
                "MRR@5": sum(1 / r if r else 0 for r in ranks) / 30,
                "median_ms": round(statistics.median(times) * 1000),
            }
        results = []
        for name, _, _, expected in cases:
            a = ask(
                Query(
                    question="What does the document say about " + name + "?",
                    doc=doc,
                    lang="en",
                ),
                owner,
            )
            results.append(
                {
                    "topic": name,
                    "expected": expected,
                    "answer": a["answer"],
                    "matched": expected.lower() in a["answer"].lower(),
                    "ms": a["elapsed_ms"],
                    "tokens": a["usage"].get("total_tokens", 0),
                }
            )
        report["generation"] = results
        print(json.dumps(report, indent=2))
    finally:
        delete(doc, owner)


if __name__ == "__main__":
    with temporary_account() as uid:
        run(uid)
