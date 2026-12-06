# Synthetic validation

## Architecture

The built React client serves patient screens and calls same-origin `/api`. FastAPI authorizes each private resource and reads PostgreSQL and private file storage. Redis carries Celery tasks. A separate worker with Poppler and Tesseract extracts report text and lab rows, then indexes the owned report. The assistant combines PostgreSQL keyword and pgvector rankings, resolves citations against current evidence, and builds its default reply from the selected sources.

```text
React → FastAPI → PostgreSQL (accounts, reports, jobs, chats and citations)
                → private originals
Scheduler → Redis → Celery worker → extraction and report indexing
```

## Verification matrix

| Check | Result | Scope |
| --- | --- | --- |
| Pinned frontend install and production build | Pass | Windows, Node.js 24, npm lockfile |
| Backend tests | Pass | 37 tests, including migrations, ownership, retry, corrections and citation validation |
| Live readiness and dependency checks | Pass | Fresh Compose volumes, PostgreSQL/pgvector, Redis, Alembic and Mailpit |
| Upload, extraction, chat and deletion | Pass | Live synthetic integration through the built client's API proxy |
| Desktop and mobile interaction | Pass | Chrome desktop and a 366 px emulated viewport |
| Hosted CI | See workflow | The workflow runs the Linux build, Pytest and a synthetic live smoke check. [GitHub Actions](https://github.com/PRANEETH-BADETI/Medical-Assistant-Chatbot/actions/workflows/verify.yml) |
| Public deployment, hosted mail and backup restoration | Unverified | The documented demo runs privately using loopback and local Mailpit |
| Clinical accuracy, broad retrieval quality and production capacity | Unmeasured | Synthetic development fixtures only |

## Measured on a local Compose stack

The parsing benchmark processed four formats representing the same synthetic report. It preserved the exact test name, value, unit and printed reference in all four, and flagged all three OCR formats for review.

| Document | Extraction time | Method |
| --- | ---: | --- |
| Text PDF | 19 ms | Native |
| Scanned PDF | 701 ms | OCR |
| PNG | 371 ms | OCR |
| JPEG | 321 ms | OCR |

The retrieval benchmark used ten authored questions and five public reference summaries. These are development questions shared by the comparators.

| Retrieval | Expected first source | Recall@3 | Median warm retrieval |
| --- | ---: | ---: | ---: |
| Token overlap | 8/10 | 10/10 | 0.1 ms |
| Hashed tokens | 10/10 | 10/10 | 0.5 ms |
| PostgreSQL hybrid | 10/10 | 10/10 | 3.7 ms |

The HTTP probe used the built client preview proxy and a warm local stack. All 100 authenticated record list requests returned the single owned report. All ten default assistant replies cited the expected first public source. Each read worker sent requests serially. The reported p95 is the observed nearest-rank sample percentile.

| HTTP operation | Requests | Concurrent workers | Median | p95 | Throughput |
| --- | ---: | ---: | ---: | ---: | ---: |
| Owned report list | 20 | 1 | 13.2 ms | 32.8 ms | 57.1 req/s |
| Owned report list | 80 | 4 | 23.1 ms | 47.1 ms | 131.9 req/s |
| Default cited reply | 10 | 1 | 22.2 ms | 44.1 ms | 37.1 req/s |

These measurements describe a small fixture on one machine. The answer probe uses deterministic evidence selection. Independent held-out accuracy, hosted generation cost, OCR accuracy on varied reports, and sustained load capacity remain unmeasured.

## Reproduce

Use the [private synthetic setup](DEPLOYMENT.md) and run from the repository root. Install the pinned backend test dependencies in a Python 3.12 environment. The document smoke test needs local Poppler on the host. The benchmark containers already include Poppler and Tesseract.

```sh
python -m pip install -r server/requirements-dev.txt
python -m pytest server/tests -q --tb=short
python -m server.tests.smoke_compose
python -m server.tests.smoke_documents
python -m server.tests.smoke_assistant
docker compose run --rm -T --no-deps migrate python -m alembic check
docker compose run --rm -T --no-deps -v "$PWD/server/tests:/app/server/tests:ro" worker python -m server.tests.benchmark_documents
docker compose run --rm -T --no-deps -v "$PWD/server/tests:/app/server/tests:ro" api python -m server.tests.benchmark_assistant --postgres
VITAAI_SMOKE_API=http://127.0.0.1:4173/api python -m server.tests.benchmark_api
```

On PowerShell, set `$env:VITAAI_SMOKE_API = 'http://127.0.0.1:4173/api'` before running the benchmark. To use non-default ports, set `VITAAI_SMOKE_INBOX` for the Mailpit HTTP endpoint and `VITAAI_API_TARGET` for the Vite proxy. The benchmark creates a generated account and removes the report and chat it uses.

## Portfolio summary

Built an owner-scoped report and chat workflow using React, FastAPI, PostgreSQL/pgvector and Celery. Verified the synthetic upload-to-chat-to-delete path against real local services. The development fixture preserved exact analyte fields in four formats and the default assistant matched the expected first citation for ten of ten questions.
