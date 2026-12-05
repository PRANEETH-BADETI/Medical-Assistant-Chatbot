# VitaAI

VitaAI is an educational medical-document assistant for synthetic data. The current backend provides verified accounts, patient-owned records, and job status. Use synthetic addresses and documents in local development.

## Local backend

Install Docker Desktop with Compose v2 and Python 3.12. Copy [the example environment](.env.example) to `.env` and fill all three blank values with distinct, random hexadecimal strings. You can generate each value with `python -c "import secrets; print(secrets.token_hex(32))"`. The PostgreSQL values configure the first initialization of the local database volume.

```sh
docker compose up --build -d
docker compose ps
docker compose exec -T worker python -m celery -A server.celery_app:celery inspect ping --timeout=5
python server/tests/smoke_compose.py
```

The API and mail inbox bind to loopback. Open [the API documentation](http://127.0.0.1:8000/docs), [readiness](http://127.0.0.1:8000/ready), and [the Mailpit inbox](http://127.0.0.1:8025). `/health` checks the API process, while `/ready` also checks migrated database access and Redis. The migration service initializes the schema and exits. Use `docker compose stop` to stop the stack while preserving the database and originals.

Register through `POST /auth/register` with an example.com address and a password of at least 12 characters. Read the six-digit code in the Mailpit inbox and submit it with the email to `POST /auth/verify`. Use form fields `username` and `password` at `POST /auth/login` to get a 30-minute bearer token. Swagger's **Authorize** dialog can obtain the token through the same login endpoint. Try `GET /auth/me` and `GET /documents`. The document list is empty for a new account. The API can read an existing owned document or job, and document ingestion is a separate implementation step.

## Backend tests

From the repository root on Windows:

```powershell
py -3.12 -m venv server/.venv
server/.venv/Scripts/python.exe -m pip install -r server/requirements-dev.txt
server/.venv/Scripts/python.exe -m pytest server/tests -q
```

On macOS or Linux use `python3.12 -m venv server/.venv` and `server/.venv/bin/python`. The suite uses temporary SQLite databases, local fixture files, an in-process HTTP client, and mail and Redis test doubles. The Compose checks exercise the live services.

## Project layout

- `server/main.py` is the FastAPI application factory. `server/foundation/` contains account verification, resource ownership, and private file storage.
- `server/migrations/` holds the database migration and the Compose role bootstrap. The migration role creates the schema. The API connects with a non-superuser role.
- `server/celery_app.py` is the separate worker entry point.
- `client/` retains the legacy Streamlit client for reference. Use the API documentation for the current backend.

The development migration creates `vitaai_*` tables. Legacy accounts and chat data would require a separately designed migration and are outside the current setup.
