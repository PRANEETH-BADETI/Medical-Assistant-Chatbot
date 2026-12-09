# Deploy the complete synthetic demo

Recommended first deployment: one Linux x86-64 VPS with Docker Compose, plus Supabase database/private storage, Brevo and Gemini. Approximately 2 vCPU / 4 GB RAM is a starting sizing suggestion, not a measured capacity guarantee. Compare current monthly price, region, backups and static IPv4 costs before purchasing. Nothing was provisioned or published by this change.

Caddy serves React over HTTPS and forwards `/api/*` to FastAPI on the private Docker network. The server also runs a Celery worker, scheduler, Redis job broker and private MiniLM embedding service. Supabase does not host those processes. Redis is needed for jobs even without caching. Pinecone is unnecessary for the existing pgvector index.

Local personal-answer quality has failed acceptance. Start with a synthetic educational staging demo. Gemini must pass the same source/date/unit checks before claiming an improvement. Paid testing remains stopped.

## Server and domain

Choose an Ubuntu/Debian x86-64 server with a stable public IP and domain/subdomain. Point its DNS A record to that IP; add AAAA only when IPv6 works. Install Docker Engine and Compose from the [official instructions](https://docs.docker.com/engine/install/ubuntu/). Compose 2.24.4 or newer is needed for `!override`. Allow inbound 80/443 and restrict SSH to the operator. Leave API, Redis, embeddings and database ports unpublished.

```sh
git clone --branch vitaai-v2 --single-branch https://github.com/PRANEETH-BADETI/Medical-Assistant-Chatbot.git
cd Medical-Assistant-Chatbot
```

Create the ignored root `.env` using a secret manager or secure transfer, then `chmod 600 .env`. Do not copy your entire laptop checkout or private traces into the public web directory. Backend secrets never belong in `VITE_*` variables. Use a distinct signing secret for a separate environment; do not casually rotate an existing live secret.

| Setting | Server value / source |
| --- | --- |
| `VITAAI_DOMAIN` | Your hostname, e.g. `health.your-domain.com`, without scheme |
| `CLIENT_ORIGIN` | Exactly `https://health.your-domain.com`, no trailing slash |
| `DATABASE_URL` | Restricted Supabase runtime role, TLS-enabled pooler URL |
| `MIGRATION_DATABASE_URL` | Migration role, TLS-enabled session pooler URL; not supplied to API/worker |
| `SECRET_KEY` | Private per-environment random secret, at least 32 bytes |
| `STORAGE_BACKEND` | `supabase` |
| `SUPABASE_URL`, `SUPABASE_STORAGE_BUCKET`, `SUPABASE_STORAGE_KEY` | Project URL, private bucket, server secret key |
| `EMAIL_PROVIDER` | `brevo` |
| `BREVO_API_KEY`, `BREVO_FROM_EMAIL` | Brevo server key and verified sender |
| `BREVO_SANDBOX` | `1` for no-delivery checks, `0` for an intended delivery test |
| `AI_PROVIDER` | `gemini` only after hosted tests are authorized |
| `AI_AGENT_ENABLED`, `AI_SYNTHETIC_STAGING` | `1` for this synthetic demo |
| `GEMINI_API_KEY` | Google AI Studio key, server-side only |
| `GEMINI_DOCUMENT_MODEL`, `GEMINI_CHAT_MODEL` | Explicit IDs selected after access, cost and quality checks |
| `AI_TEST_BUDGET_USD`, `AI_TEST_BUDGET_ID` | Preserve approved values and durable ledger; do not reset to resume tests |
| `SEMANTIC_MODEL` | `all-minilm:22m` |
| `SEMANTIC_MODEL_REVISION` | `1b226e2802dbb772b5fc32a58f103ca1804ef7501331012de126ab22f67475ef` |
| `POSTGRES_PASSWORD`, `POSTGRES_ADMIN_PASSWORD` | Base Compose requires legacy values for interpolation; these do not configure Supabase. Preserve existing private values or generate unused local values for a fresh deployment. |

The hosted override sets `RAG_MODEL_URL=http://embeddings:11434`; it never uses the laptop endpoint. It removes API port publication and the Mailpit dependency. Use all three Compose files below, not bare `docker compose up`.

**Gemini blocker:** the current shared staging ledger has reached 96 calls. Its reviewed pricing supports only `gemini-3.1-flash-lite`. Changing model IDs or adding a key will not bypass the ceiling. A newly authorized budget/rate policy and bounded synthetic run are required before Gemini generation can resume. No budget guard was removed here.

Suggested comparison: a multimodal Flash-family model for one-time report analysis, Flash-Lite for ordinary chat, and Flash on difficult multi-report/date questions. These are candidates, not established winners. Consult the [current catalog](https://aistudio.google.com/docs/models) and [prices](https://aistudio.google.com/docs/pricing). Separate chat/document settings already exist; chat planning and answering still share the chat model, and automatic summaries share the document model. There is no independent specialist model for every stage yet.

Retain the existing 384-dimensional MiniLM index initially. Gemini embeddings require deliberate dimension/index migration and re-indexing, not just a changed environment variable.

## Build and start on the Linux server

Define a helper so every command selects the correct files/project:

```sh
dc() { docker compose -p vitaai-hosted --env-file .env -f compose.yaml -f compose.supabase.yaml -f compose.hosted.yaml "$@"; }
dc config --quiet
dc build api worker web
dc up -d embeddings redis
dc exec embeddings ollama pull all-minilm:22m
dc exec embeddings ollama list
```

Check the full embedding digest against `SEMANTIC_MODEL_REVISION` using the private service's `/api/tags` metadata. The app also enforces this pin. If a tag changes, review/re-index deliberately rather than silently changing the revision.

Back up the database and originals before migrations. The existing migration role's default privileges must grant runtime access to newly created tables, including `vitaai_browser_sessions`. Do not grant schema ownership to the runtime role.

```sh
dc run --rm migrate
dc up -d api worker scheduler web
dc ps
curl --fail https://health.your-domain.com/api/ready
```

Use your hostname in `curl`. Caddy obtains/renews TLS certificates when DNS and inbound ports are correct; preserve `caddy_data`. See [Caddy's SPA/API patterns](https://caddyserver.com/docs/caddyfile/patterns). The selected commands do not start local PostgreSQL or Mailpit. Broker and embedding model volumes stay private. Do not use `down -v` as a routine stop/update command.

## Verify the deployed website

Authorize the server's stable outbound IP in Brevo, verify sender/domain DNS and check actual verification-mail receipt. Laptop IP authorization does not cover the server. Register with matching password confirmation, sign in, refresh, close/reopen the browser and sign out.

Browser sessions have no server-side age limit. An HttpOnly, SameSite cookie is Secure under HTTPS, with a 400-day browser retention request (browsers may cap/clear it). Sign-out revokes it in the database; disabled accounts are denied. API-script bearer tokens remain short-lived and separate. Cleared/revoked cookies still require login; no application can guarantee permanent browser storage.

Upload explicitly synthetic TXT, PDF and image reports. Verify jobs, originals, exact measurements, timeline and trends. After a bounded Gemini run is authorized, repeat failed overview, platelet, sugar and missing-MRI cases, historical-medication and newer-positive-test questions. Judge conclusions and chronology against originals, not `generated` status. Check second-account isolation, deletion and backup restoration. Keep records synthetic until privacy, provider terms and medical scope support broader use.

Use `dc logs --tail 50 api worker scheduler` privately for diagnostics. `/ready` checks dependencies, not model budget/answer quality or inbox delivery. Never publish secrets or raw health payloads.

## Updates and rollback

Record the deployed commit and take a backup. Fetch/review `vitaai-v2`, rebuild, migrate separately, restart selected services and retest through HTTPS. Stop safely with `dc stop web api worker scheduler`; preserve volumes and Supabase. Roll back code only when schema-compatible; do not automatically downgrade/erase a live database.

Local build/config checks do not prove VPS capacity, DNS/TLS, external email delivery, backup restoration or Gemini quality. Those require the selected host/domain and authorized provider tests. No public deployment has been performed.
