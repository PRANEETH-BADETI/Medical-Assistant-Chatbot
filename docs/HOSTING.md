# Deploy the educational demo

For the card-free portfolio deployment, follow [Render Free deployment](RENDER.md).
The VPS instructions below retain the separate Celery runtime.

Recommended first deployment: one Linux x86-64 VPS with Docker Compose, plus Supabase database/private storage, Brevo and Gemini. Approximately 2 vCPU / 4 GB RAM is a starting sizing suggestion, not a measured capacity guarantee. Compare current monthly price, region, backups and static IPv4 costs before purchasing. Nothing was provisioned or published by this change.

Caddy serves React over HTTPS and forwards `/api/*` to FastAPI on the private Docker network. The server also runs a Celery worker, scheduler, Redis job broker and uses Google embeddings. The local embedding service is optional. Supabase does not host those processes. Redis is needed for jobs even without caching. Pinecone is unnecessary for the existing pgvector index.

Local personal-answer quality has failed acceptance. Start with a synthetic educational staging demo. Gemini must pass the same source/date/unit checks before claiming an improvement. Testing is bounded by the explicitly approved cumulative allowance; that allowance is not an ongoing production budget.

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
| `GEMINI_PLANNER_MODEL`, `GEMINI_SUMMARY_MODEL` | Optional independent planning/greeting/citation-repair and health-summary models |
| `AI_TEST_BUDGET_USD`, `AI_TEST_BUDGET_ID` | Preserve approved values and durable ledger; do not reset to resume tests |
| `AI_TEST_MAX_CALLS` | Defaults to 96; extending this needs authorization and does not reset dollar reservations |
| `EMBEDDING_PROVIDER` | `gemini` for Google gemini-embedding-001, normalized 768-dimensional vectors |
| `SEMANTIC_MODEL`, `SEMANTIC_MODEL_REVISION` | Used only for the optional pinned local embedding adapter |
| `POSTGRES_PASSWORD`, `POSTGRES_ADMIN_PASSWORD` | Base Compose requires legacy values for interpolation; these do not configure Supabase. Preserve existing private values or generate unused local values for a fresh deployment. |

The hosted override sets `RAG_MODEL_URL=http://embeddings:11434`; it never uses the laptop endpoint. It removes API port publication and the Mailpit dependency. Use all three Compose files below, not bare `docker compose up`.

**Spending control:** the owner authorized extending the existing cumulative test ceiling to $1.50, preserving the same ledger, earlier reservations and calls. The call ceiling is 512 to cover corpus embedding batches. Generation and Google embeddings share this durable limit. Missing budget configuration denies paid calls. Do not rename/reset the ledger to bypass it. Keep a deliberate limit after deployment; operators can control spending even on a public demo.

The existing database dollar ceiling is durable: changing only `AI_TEST_BUDGET_USD` does not raise that existing ceiling. Any future increase needs an explicitly authorized, reviewed update to the existing policy/ledger. The current test allowance is not an ongoing production budget. Budget exhaustion has a distinct chat message so it is not mistaken for a broken model connection.

Current synthetic configuration: `gemini-3.5-flash-lite` for planning, greetings, one bounded citation-only repair and document extraction; `gemini-3.6-flash` for patient answers and saved summaries. Set the four stage variables explicitly. Blank planner/summary settings retain compatibility with the earlier shared-provider configuration. These are task-specific uses of general models, not medically validated specialist models. Consult the [current catalog](https://aistudio.google.com/docs/models) and [prices](https://aistudio.google.com/docs/pricing). Metadata access and a small synthetic check do not prove broad clinical quality.

The reservation policy includes maximum output/thinking tokens and a 10% cushion. Flash reservations use its higher announced January 2027 rates even during the December discount. Planning/citation repair use minimal thinking; patient/report tasks use low thinking, with bounded output. No paid search tools or automatic paid fallback were added. A hosted validation failure can attempt one citation-only repair using the lightweight model; answer text stays fixed and all source/unit/number checks run again.

Migration 0011 supports model-tagged dimensions during the transition. Reindex public references with `python -m server.foundation.semantic`; reindex an explicitly approved private profile with `python -m server.foundation.semantic --profile PROFILE_UUID`. Restarting a server never automatically re-embeds the corpus. Never send unapproved medical content to a provider.

## Build and start on the Linux server

Define a helper so every command selects the correct files/project:

```sh
dc() { docker compose -p vitaai-hosted --env-file .env -f compose.yaml -f compose.supabase.yaml -f compose.hosted.yaml "$@"; }
dc config --quiet
dc build api worker web
dc up -d redis
```

Google mode requires no Ollama download or service. For optional local embeddings, explicitly select the `local-embeddings` Compose profile, initialize the pinned MiniLM weights and set `EMBEDDING_PROVIDER=local`; review/reindex deliberately.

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

See [DATA_SOURCES.md](DATA_SOURCES.md) for the approved MIMIC demo provenance, shifted dates and limits. Test same-account profile boundaries as well as separate-account isolation before public release.


Application spending limits are optional: `AI_SPENDING_CAP_ENABLED=0` explicitly disables both the shared dollar ceiling and call ceiling. The current local configuration uses this setting at the owner's request. Historical ledger entries are retained. With the default `1`, budget configuration and the existing durable ceiling are enforced. Provider billing, quotas, request size limits and answer validation remain separate. No automatic paid tests are implied by disabling the cap.
