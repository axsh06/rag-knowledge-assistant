# Atlas — document Q&A with inspectable evidence

Upload a handbook, ask a question and expand the original passages beneath the answer. The Russian-language interface displays the filename, PDF page, model and response time. Try English documents first with the small local models.

![Atlas browser demo](preview.png)

## Run locally

Start Ollama on the host (open the app or run `ollama serve`) and start Docker Desktop. Then run

```sh
ollama pull all-minilm
ollama pull qwen2.5:0.5b
docker compose up -d --build
```

Open [Atlas](http://localhost:8123) or the [interactive API](http://localhost:8123/docs). The first request can take longer while the model loads. Docker must be able to reach Ollama via host.docker.internal. Stop with `docker compose down`. The database volume persists.

For a quick demo, upload a TXT containing “Atlas support opens at 9 AM every weekday.” Ask “When does Atlas support open?” Expand the passage to check the time.

Optional paid provider: copy .env.example to .env, set OPENAI_API_KEY and recreate the API container. This sends document chunks and questions to OpenAI for embedding and generation. Re-upload documents after switching providers. Each encoder has its own index namespace. No cloud credentials are needed for local mode.

## How it works

```mermaid
flowchart LR
  UI[Browser] --> API[FastAPI]
  API --> Parse[Extract pages and split text]
  Parse --> Embed[Batch embeddings]
  Embed --> DB[(PostgreSQL + pgvector)]
  API --> Query[Embed question]
  Query --> DB
  DB --> Context[Rank and filter passages]
  Context --> LLM[Ollama or OpenAI]
  Context --> UI
  LLM --> UI
```

- POST /documents accepts multipart file uploads. UTF-8 TXT and Markdown count as one page. PDFs require a text layer. Limits are 5 MB, 100 pages and 100,000 characters. Failed indexing rolls back. SHA-256 prevents duplicate work.
- GET /documents lists indexed files. DELETE /documents/{id} removes passages with a cascading foreign key.
- POST /search takes JSON such as `{"question":"When does support open?","hybrid":false}`. Add an integer doc to restrict the search. Exact cosine search returns five hits. Hybrid mode adds a capped PostgreSQL full-text bonus.
- POST /ask passes up to three hits scoring at least 0.32 to the model. The threshold is a heuristic. Replies of up to six words require lexical overlap and matching numeric tokens. This can reject paraphrases and miss unsupported claims. Source excerpts come directly from stored text. They allow manual verification and do not prove every generated claim. The browser keeps history until reload or deletion. Each question is independent.

## Reproduce the evaluation

With the database and local models running, use Python 3.13 or 3.14 on the host.

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q
python -m evaluation.benchmark
python -m evaluation.chunking
```

The integration tests substitute model responses and exercise real PostgreSQL. The benchmark generates a ten-page synthetic English PDF and removes it after evaluation. Each page has three queries, including a paraphrase.

| Retrieval | Recall@3 | MRR@5 | Median search |
|---|---:|---:|---:|
| Dense | 29/30 | 0.942 | 20 ms |
| Hybrid | 29/30 | 0.942 | 22 ms |

Dense remains the default. On ten additional generation prompts, eight responses contained the expected string. The model incorrectly denied that support hours and library hours were present. This small substring check cannot measure factual accuracy in general. [Raw answers, latency and token counts](evaluation/results.json). Local inference incurred no external API charges. Hardware and energy costs were not measured.

The [chunk experiment](evaluation/chunking.txt) flattens the facts into one paragraph. Exact phrase reranking did not improve top-one fact coverage. The 500-character setting fits the whole fixture in a single passage, so its perfect coverage says little about long documents.

## Boundaries

This is a single-user localhost demo with a shared library, a per-process limit of 60 POSTs/minute and development database credentials. Keep it off public networks. Use trusted files. Prompt instructions cannot fully prevent document injection. Scanned pages need OCR before upload. Russian retrieval, long documents, cloud inference and concurrent workloads need separate evaluation.
