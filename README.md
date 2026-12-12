# VitaAI

VitaAI is an educational medical-document assistant for synthetic data. The backend provides verified accounts, patient-owned document storage, background PDF and image processing, reviewable laboratory results, and a cited assistant. Use synthetic addresses and documents in local development.

- [Validation results and benchmark commands](docs/VALIDATION.md)
- [Private synthetic demo setup](docs/DEPLOYMENT.md)

## Current cloud-connected preview

With the private root `.env` already configured, Docker Desktop running, Node.js installed, and `npm ci --prefix client` completed once, start the application from the repository root:

```powershell
.\scripts\run.ps1
```

Open http://localhost:5173 or http://127.0.0.1:5173. The script honors `AI_PROVIDER` in the private `.env` and selects the Supabase-backed API on port 8013. Gemini mode starts only the local embedding service; local mode also warms the local generation model. Use `-AI local` or `-AI gemini` to select a profile explicitly. There is no automatic paid fallback. Do not mix this with older previews on other API ports. It builds the backend and frontend, starts document jobs and reuses a compatible preview. Keep the terminal open when it starts the frontend. Browser sessions survive refresh; sign out to revoke the session.

The six patient sections are Overview, My Records, Biomarkers, Timeline, AI Assistant and Visit Preparation. PDF, PNG, JPEG and UTF-8 TXT records support AI analysis, exact source values, optional corrections, dated compatible trends and source-linked chat. Visit briefs reuse current analysis and export a reviewable PDF. Raw scan images are not a validated diagnostic input.

See [the current architecture](docs/ARCHITECTURE.md), [validation limitations](docs/VALIDATION.md) and [hosting guide](docs/HOSTING.md). Gemini planning/greetings/citation repair, document analysis, answering and summaries have separate stage settings. The synthetic spending guard remains fail-closed and does not disable local Ollama. Cached records and trends remain available with either provider. Public hosting and clinical readiness have not been established.

## Isolated local backend (alternative setup)

Install Docker Desktop with Compose v2 and Python 3.12. Create a private root `.env` if you have a fresh checkout. Follow the [local environment instructions](docs/DEPLOYMENT.md#run-the-built-demo-locally) to generate its three local secrets. The PostgreSQL values configure the first initialization of the local database volume.

```sh
docker compose up --build -d
docker compose ps
docker compose exec -T worker python -m celery -A server.celery_app:celery inspect ping --timeout=5
python server/tests/smoke_compose.py
```

The API and mail inbox bind to loopback. Open [the API documentation](http://127.0.0.1:8000/docs), [readiness](http://127.0.0.1:8000/ready), and [the Mailpit inbox](http://127.0.0.1:8025). `/health` checks the API process, while `/ready` also checks migrated database access and Redis. The migration service initializes the schema and exits. Use `docker compose stop` to stop the stack while preserving the database and originals.

## Patient interface

With the backend running, install Node.js 22.12 or later and run:

```sh
cd client
npm ci
npm run dev
```

Open [VitaAI](http://127.0.0.1:5173). Create an account with an example.com address, a password of at least 12 characters and a matching password confirmation. Read the six-digit code in [Mailpit](http://127.0.0.1:8025), verify your account, and sign in. Browser sessions use an HttpOnly cookie and survive refreshes without a 30-minute logout. Sign out to revoke the current browser session. See [hosting instructions](docs/HOSTING.md) for the separate HTTPS deployment configuration.

From **My records**, upload a synthetic document and wait for processing. Open the original or compare a lab result with its source page before submitting a correction. **Ask about this report** scopes a new conversation to that report. The Assistant also supports general questions, such as “What is a CBC?” Use **Settings** to find the report and conversation deletion controls or sign out.

Run `npm run build` from `client/` to generate `client/dist/`. Use `npm run preview` to inspect the local build. Both local servers proxy `/api` to the loopback FastAPI service. For a different local API port, set `VITAAI_API_TARGET` in the shell before running Vite. In PowerShell, use `$env:VITAAI_API_TARGET = 'http://127.0.0.1:8010'`.

Swagger's **Authorize** dialog uses the same login endpoint for direct API testing.

## Process a synthetic document

1. Send one PDF, PNG, or JPEG as the multipart `file` field at `POST /documents`. The file limit is 10 MiB, and the worker accepts PDFs of up to 12 pages. Uploading the same bytes to the same account returns the existing document and job.
2. Poll `GET /jobs/{job_id}`. The scheduler dispatches queued jobs about every ten seconds. Jobs can finish as `ready`, `needs_review`, or `failed`. Requeue a failed job with `POST /jobs/{job_id}/retry`.
3. Read `GET /documents/{id}/extraction` for page text and source-linked lab rows. Poppler reads native PDF text. Tesseract reads scans and images locally in English. OCR results require review, and unclear rows remain available as source text. Range flags compare only recognizable values and ranges printed on the same row.
4. Send a correction to `PATCH /documents/{id}/results/{result_id}` with the current `version`, `name`, `value`, optional `unit` and optional `reference`. The original extraction remains visible with its own uncertainty.
5. Download the original using `GET /documents/{id}/download`. Use `DELETE /documents/{id}` to remove it and its jobs and extraction. The API hides the document immediately and returns 202 if the worker needs to finish cleanup.

## Ask the assistant

1. Authorize in Swagger and create a conversation with `POST /conversations`.
2. Send a question to `POST /conversations/{conversation_id}/messages`. Try `{"question":"What is a CBC?","scope":"general"}` for a curated reference, or ask `What was my demo analyte value?` after uploading the synthetic report. Use `document_id` to select a specific report.
3. Ask a follow-up in the same conversation, such as `What were its units?`. Responses include a status and citations with source links or exact report pages. Values under review include the original evidence and a review message.
4. Read or delete a conversation through its routes. Deleting a report removes its evidence from prior assistant replies. Questions the user entered remain in the conversation until it is deleted.

PostgreSQL runs keyword search and pgvector similarity search separately and the API combines the rankings. The isolated extractive fallback assembles replies from selected evidence. The current preview uses a real LangGraph agent with local Ollama generation by default; hosted generation is separately configurable. Verified reference retrieval uses the versioned MedlinePlus corpus. Model education without a retrieved reference is labeled separately. Private report text stays in patient-scoped tables.

To evaluate an optional local Ollama model, download `all-minilm:22m` or `qwen2.5:0.5b-instruct` and set `RAG_EMBEDDING_MODEL` or `RAG_ANSWER_MODEL` in the local environment. Set `RAG_MODEL_URL` to a reachable local Ollama address. The Compose default points at `http://host.docker.internal:11434`. MiniLM reorders eligible evidence and Qwen selects citation IDs. The server verifies the IDs and constructs the response from the source. The benchmark command is:

```sh
python -m server.tests.benchmark_assistant --url http://127.0.0.1:11434 --embedding-model all-minilm:22m --answer-model qwen2.5:0.5b-instruct
```

## Backend tests

From the repository root on Windows:

```powershell
py -3.12 -m venv server/.venv
server/.venv/Scripts/python.exe -m pip install -r server/requirements-dev.txt
server/.venv/Scripts/python.exe -m pytest server/tests -q
```

On macOS or Linux use `python3.12 -m venv server/.venv` and `server/.venv/bin/python`. The suite uses temporary SQLite databases, local fixture files, an in-process HTTP client, and mail and Redis test doubles. Native-PDF tests use Poppler when available. With Compose running, `python -m server.tests.smoke_assistant` verifies the live assistant and `python -m server.tests.smoke_documents` exercises generated text PDFs, scanned PDFs, PNGs, and JPEGs. The document smoke test uses local `pdftoppm`.

## Project layout

- `server/main.py` is the FastAPI application factory. `server/foundation/` contains account verification, resource ownership, and private file storage.
- `server/migrations/` holds the database migration and the Compose role bootstrap. The migration role creates the schema. The API connects with a non-superuser role.
- `server/celery_app.py` defines the worker and scheduler. PostgreSQL owns job status and retry state, while Redis carries task messages.
- `client/src/` is the React patient interface. The old Streamlit files are kept in `client/` for reference.

The development migration creates `vitaai_*` tables. Legacy accounts and chat data would require a separately designed migration and are outside the current setup.


### Patient profiles and Google retrieval

Use the header profile selector to switch between isolated patient histories without signing out. Add, rename or delete profiles in **Account & privacy**; each has its own reports, conversations, trends and summaries. Select the intended profile before upload: patient names are not automatically matched.

The configured cloud retrieval path uses Google `gemini-embedding-001` with 768-dimensional vectors stored in Supabase/pgvector. The public reference index is separate from private profiles. Both embedding and generation calls share the configured durable spending limit; missing budget configuration blocks paid calls. The hosted Compose setup does not require Ollama in Google mode. See [data sources and demo provenance](docs/DATA_SOURCES.md) and [hosting](docs/HOSTING.md).


Application spending limits are optional: `AI_SPENDING_CAP_ENABLED=0` explicitly disables both the shared dollar ceiling and call ceiling. The current local configuration uses this setting at the owner's request. Historical ledger entries are retained. With the default `1`, budget configuration and the existing durable ceiling are enforced. Provider billing, quotas, request size limits and answer validation remain separate. No automatic paid tests are implied by disabling the cap.
