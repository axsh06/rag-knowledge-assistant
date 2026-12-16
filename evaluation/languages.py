"""Three languages, three topics, paraphrases, cross-language search and missing facts."""

import json
from io import BytesIO

from fastapi import UploadFile

from app.main import Query, ask, models, upload

from .benchmark import temporary_account

data = [
    (
        "ru",
        "Библиотека открывается в 09:30. Книги выдают на 14 дней.",
        "Во сколько открывается библиотека?",
        "09:30",
    ),
    (
        "kk",
        "Асхана сағат 12:45-те ашылады. Түскі ас 950 теңге тұрады.",
        "Асханада түскі астың бағасы қанша?",
        "950",
    ),
    (
        "en",
        "The airport bus runs every 25 minutes. Tickets cost 700 tenge.",
        "How often does the airport bus run?",
        "25",
    ),
]
extra = [
    ("en", "When does the library open?", 0, "09:30"),
    ("ru", "Сколько стоит обед в столовой?", 1, "950"),
    ("kk", "Әуежайға автобус неше минут сайын жүреді?", 2, "25"),
]
unknown = [
    ("ru", "Сколько стоит билет в музей?"),
    ("en", "What is the capital of Brazil?"),
    ("kk", "Мектептің мекенжайы қандай?"),
]


def run(owner):
    docs = [
        upload(UploadFile(BytesIO(text.encode()), filename=lang + ".txt"), owner)["id"]
        for lang, text, _, _ in data
    ]
    rows = []
    for lang, q, i, expected in (
        [(lang, q, i, e) for i, (lang, _, q, e) in enumerate(data)]
        + extra
        + [(l, q, None, None) for l, q in unknown]
    ):
        a = ask(Query(question=q, lang=lang), owner)
        answer = a["answer"]
        rows.append(
            {
                "lang": lang,
                "question": q,
                "expected": expected,
                "answer": answer,
                "top1": bool(a["sources"] and a["sources"][0]["doc"] == docs[i])
                if i is not None
                else None,
                "matched": expected in answer
                if expected
                else answer.startswith(("Недостаточно", "Insufficient", "Құжаттарда")),
            }
        )
    print(
        json.dumps(
            {"encoder": models.encoder, "model": models.model, "cases": rows},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    with temporary_account() as uid:
        run(uid)
