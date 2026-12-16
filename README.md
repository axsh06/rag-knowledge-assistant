# Atlas 2.0 · Multilingual document Q&A

**[Open the free browser demo](https://axsh06.github.io/rag-knowledge-assistant/)** · Choose your language and select **Try a sample**. No account or running developer machine is required.

The GitHub Pages edition runs entirely in the visitor’s browser. It ranks matching sentences by word prefixes and shows the original passages. Optional Qwen2.5 0.5B generation uses Transformers.js and downloads a large model on first use. PDF parsing and AI require external libraries. If generation fails, the app labels the search fallback. Files and conversations stay in browser local storage, subject to browser quotas. Clear data before leaving a shared device. Use synthetic documents for this demo.

The full edition below adds accounts, PostgreSQL, semantic search and the larger server-side model. Its benchmark scores apply only to that edition.

## Full edition

A FastAPI and pgvector workspace for asking questions in English, Russian and Kazakh. Each answer includes the retrieved passages, page numbers and elapsed time. Users can resume saved conversations, inspect token usage and check the underlying evidence.

![Atlas workspace](preview.png)

## Local setup

Start Docker Desktop and Ollama on the host. Run the following in the repository root.

```sh
ollama pull qwen3-embedding:0.6b
ollama pull qwen2.5:3b
docker compose up -d --build
```

Open [Atlas](http://localhost:8123), choose your language, select **Create account**, enter a username and a unique password of at least ten characters, then choose **Try a sample**. The example uploads a small library notice and asks about opening hours. Expand the source to check the answer. [Interactive API](http://localhost:8123/docs) uses the same browser session.

Stop with `docker compose down`. The local database volume persists. On upgrade, old ownerless documents remain outside all accounts. Upload them again to index with the new encoder.

Optional paid provider — copy .env.example to .env and set OPENAI_API_KEY before recreating the API container. Documents and queries will be sent to OpenAI. Switching encoders requires re-uploading files. The published evaluation uses Ollama only.

## Design

```mermaid
flowchart LR
  UI[Browser] --> Auth[FastAPI session]
  Auth --> Parse[Extract pages and split text]
  Parse --> Embed[Batch embeddings]
  Embed --> DB[(PostgreSQL + pgvector)]
  Auth --> Query[Embed question]
  Query --> DB
  DB --> Context[Owner-scoped retrieval]
  Context --> LLM[Ollama or OpenAI]
  LLM --> History[Saved answers and passages]
  History --> UI
  History --> Metrics[Per-account analytics]
```

- Accounts use salted scrypt hashes. A random seven-day HttpOnly cookie identifies a server-side session. Document identity includes the owner, encoder and content hash. Search filters by owner before scoring.
- POST /documents accepts UTF-8 TXT, Markdown or PDFs with a text layer. Limits are 5 MB, 100 pages and 100,000 characters. Chunks retain page numbers. Search uses cosine similarity with an optional full-text bonus.
- POST /ask accepts question, optional doc, thread, hybrid and lang (ru, kk, en). Up to three passages scoring at least 0.32 are passed to the model. The threshold and short-answer checks are heuristics. Inspect sources before relying on the output.
- GET /history restores conversations. A thread groups independent questions. Ask self-contained questions. Removing a document stops future retrieval. Saved answers keep their quoted text until you delete the corresponding chats.
- GET /profile aggregates saved chat counts, requests, generation API token totals and mean answer time. Deleting chats also removes their contribution. Embedding tokens are excluded.

## Isolated public demo

The optional Docker stack starts a temporary Cloudflare Quick Tunnel. It uses a separate in-memory PostgreSQL instance and host Ollama. Only the web API is forwarded. Use synthetic data and disposable credentials. The public upload limit is 16 KB for TXT or Markdown. The link depends on the host, Docker, Ollama and tunnel staying online. Stopping the demo database discards its contents.

```sh
export DEMO_PASSWORD=$(openssl rand -hex 24)
docker compose -f compose.demo.yaml up -d --build
docker compose -f compose.demo.yaml logs tunnel
# Stop the demo in the same shell
docker compose -f compose.demo.yaml down
```

This is a portfolio demo. It has a shared per-process request limit, no email verification or account recovery, and no guarantee against prompt injection. A permanent service would need operational monitoring, per-account quotas and a retention policy.

## Reproduce the tests

With the local stack running, use Python 3.13 or 3.14 on the host.

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q
python -m evaluation.languages
python -m evaluation.benchmark
python -m evaluation.chunking
```

CI uses a real PostgreSQL instance and simulated model calls. The evaluation scripts use real models. The multilingual and PDF suites create temporary accounts and remove them at the end.

### Observed results

| Experiment | Result |
|---|---|
| [English PDF](evaluation/results-v2.json), 30 queries over 10 pages | Dense and hybrid Recall@3 and MRR@5 both 1.00 |
| Median retrieval time on the test Mac | Dense 31 ms, hybrid 41 ms |
| English answer substring checks | 10 of 10 |
| [Multilingual](evaluation/languages.json), including three cross-language queries | Correct document ranked first on 6 of 6 answerable questions |
| Missing information | 3 of 3 abstentions |

These are small synthetic regression fixtures. A matching number does not guarantee fluent or correct translation. In one Russian query about a Kazakh lunch menu, the answer retained the correct price but used Kazakh. The [chunking experiment](evaluation/chunking-v2.txt) compares three passage lengths on a single paragraph. The largest chunk contains the whole input. Original [v1 results](evaluation/results.json) are retained for comparison.

## Independent cloud server

The optional cloud stack uses a Linux host with Docker Compose, a DNS name pointing to the host and inbound TCP ports 80 and 443. Caddy terminates HTTPS. PostgreSQL and Ollama have no published host ports. Allow enough RAM for both models and storage for model downloads, the database and backups. Initial startup pulls the model weights. No Mac service or tunnel is involved.

On a fresh server, run the following from the repository root. Keep the generated password across updates. The first line refuses to overwrite an existing environment file.

```sh
(umask 077; set -C; printf 'DOMAIN=%s\nDB_PASSWORD=%s\n' 'atlas.example.org' "$(openssl rand -hex 32)" > .env.cloud)
# Replace atlas.example.org in .env.cloud with your real DNS name.
docker compose --env-file .env.cloud -f compose.cloud.yaml up -d --build
docker compose --env-file .env.cloud -f compose.cloud.yaml ps -a
```

The prepare service should exit with code 0. Confirm HTTPS at /health and run the sample from a new account. Public mode restricts uploads to TXT and Markdown up to 16 KB. Accounts start empty. Private local data is never uploaded automatically. Named volumes survive container replacement. Do not use down -v unless you intend to erase data. Store periodic database dumps securely off the server.

```sh
(umask 077; docker compose --env-file .env.cloud -f compose.cloud.yaml exec -T db pg_dump -U postgres -Fc postgres > "atlas-$(date +%Y%m%d-%H%M%S).dump")
```
