# Private synthetic demo

For the complete single-server HTTPS stack, use [HOSTING.md](HOSTING.md), `compose.hosted.yaml` and the frontend Dockerfile. The instructions below also retain the older local/private alternatives. Public deployment and hosted AI acceptance have not been completed.

Use a fresh Compose project and generated accounts and reports. The API, development mail inbox, and preview bind to loopback. The database and originals use named volumes. Keep those volumes and the environment file private.

## Local AI for development

`.\scripts\run.ps1` honors the configured provider; `-AI local` explicitly selects local Ollama generation. Gemini mode initializes only the local MiniLM embedding service on port11435. Both profiles use the same authenticated API, jobs, retrieval and React screens. A compatible Ollama runtime and the selected local weights are required once. This checkout prefers the verified portable0.40.21 runtime under ignored docs/private; the system installation is preserved. The script does not download model files implicitly.

Configure private `.env` values `AI_PROVIDER=ollama`, `OLLAMA_CHAT_MODEL=gemma3:4b`, `OLLAMA_DOCUMENT_MODEL=gemma3:4b`, `OLLAMA_MODEL_REVISION=<installed digest>` and `RAG_MODEL_URL=http://host.docker.internal:11435`. MiniLM embedding settings remain unchanged. Both generation models currently share the revision pin and should name the same model. Local vision renders supported PDF pages into images before inference. Cloud-backed database/storage still require network access; local inference does not make the entire application offline.

The local service is launched with cloud inference disabled. Its adapter accepts only a local origin, checks installed model metadata/revision, rejects cloud aliases and has no paid fallback. On a CPU-only laptop it may take substantially longer than hosted generation; document/insight leases and request limits allow for that. It is a development option, not evidence of clinical quality or production capacity.

For deployment, choose `AI_PROVIDER=gemini` and the configured Gemini model IDs through the host secret/configuration manager. The local script supports `-AI gemini`; it does not reset or raise the existing paid-test budget. Do not expose Ollama publicly.

## Existing Supabase-connected workspace

Run `.\scripts\run.ps1` from the repository root, then open http://localhost:5173. This selects Compose project `vitaai-supabase-staging`, API 8013, and the Supabase override. It requires the existing ignored `.env`; never put service credentials in frontend variables. Keep older Compose projects stopped or separate rather than deleting their volumes.

Required cloud configuration: SSL-enabled runtime `DATABASE_URL`, migration `MIGRATION_DATABASE_URL`, `SUPABASE_URL`, private `SUPABASE_STORAGE_BUCKET`, server-only `SUPABASE_STORAGE_KEY`, `SECRET_KEY`, and the selected model provider key/model IDs. Brevo uses `BREVO_API_KEY` and a verified `BREVO_FROM_EMAIL`. Configure `AI_PROVIDER=gemini`, `AI_AGENT_ENABLED=1`, and explicitly enable synthetic AI staging. MiniLM embeddings currently use Ollama through `RAG_MODEL_URL` with a pinned `SEMANTIC_MODEL_REVISION`; that endpoint must be reachable from the worker and API.

The existing synthetic testing allowance uses `AI_TEST_BUDGET_USD=1` and a shared durable ledger. It cannot reset itself on container restart. Do not remove the guard, change its identity, or raise its ceiling to continue tests without authorization.

For eventual hosting, deploy the client behind HTTPS with `/api` routed to FastAPI, run Celery worker and scheduler continuously, and provide a private Redis broker reachable by those services. Redis is used for background jobs even without response caching. Host the embedding service or deliberately replace/re-index its model. Supply secrets through the host's secret manager, set the exact HTTPS `CLIENT_ORIGIN`, run migrations separately, test Brevo inbox receipt, database/storage backup restoration, and tenant isolation. Supabase hosts database and originals; it does not host the entire Python/React/Redis runtime. No public deployment was performed.

## Run an isolated local demo (alternative)

1. Install Docker with Compose v2, Python 3.12, and Node.js 22.12 or later. For a fresh checkout without a root `.env`, run this command from the repository root. It creates the file without overwriting an existing one. Start with new database volumes so the initial PostgreSQL roles use those values.

   ```sh
   python -c "from pathlib import Path; from secrets import token_hex; f=Path('.env').open('x', encoding='ascii'); f.writelines(k+'='+token_hex(32)+'\n' for k in ('POSTGRES_ADMIN_PASSWORD','POSTGRES_PASSWORD','SECRET_KEY')); f.close()"
   ```

   The instructions below use default ports. If your root `.env` sets `VITAAI_API_PORT` or `VITAAI_MAIL_PORT`, use those ports instead, and export `VITAAI_API_TARGET` in the Vite terminal before starting the frontend.
2. Run the backend from the checkout root.

   ```sh
   docker compose up -d --build
   curl --fail http://127.0.0.1:8000/ready
   ```

3. Build and serve the local preview.

   ```sh
   cd client
   npm ci
   npm run build
   npm run preview
   ```

4. Open [the preview](http://127.0.0.1:4173). Register with a fresh example.com address, collect the code in [Mailpit](http://127.0.0.1:8025), then sign in. With Python available from the repository root, generate a synthetic report in a local temporary directory.

   ```sh
   python -c "from pathlib import Path; from tempfile import gettempdir; from server.tests.document_fixtures import report_pdf; p=Path(gettempdir())/'vitaai-synthetic.pdf'; p.write_bytes(report_pdf()); print(p)"
   ```

5. Upload the generated PDF. When it is ready, open the original, inspect its extracted result, and ask “What was my demo analyte value?” through **Ask about this report**. Confirm that the answer references page 1. Delete the report and reopen the conversation to see its removed-source state.
6. Stop the preview and run `docker compose stop` from the root. This preserves the database and original-file volumes.

## Serve a built client on an approved private host

Keep the Compose services bound to loopback on the host. Build the client and copy only `client/dist/` into the static document root. A reverse proxy can serve the static client and route relative API calls to FastAPI. This example uses Caddy on the same host and binds the demo to loopback. [Caddy reverse proxy and SPA patterns](https://caddyserver.com/docs/caddyfile/patterns).

```caddyfile
http://127.0.0.1:8080 {
    bind 127.0.0.1

    handle_path /api/* {
        reverse_proxy 127.0.0.1:8000
    }

    handle {
        root * /srv/vitaai/client
        try_files {path} /index.html
        file_server
    }
}
```

Set the document root to the directory containing the built `index.html`. Run `caddy validate --config /path/to/Caddyfile --adapter caddyfile` on the intended host. Verify that `/api/ready` returns ready, requesting `/records` serves the SPA, and a private API call without a bearer token returns 401. Use approved private access for remote viewing and keep Mailpit reachable only to the demo operator.

For a persistent environment, back up the database and originals together before applying migrations, and verify that a restore can recover both. Keep the migration role separate from the runtime role. The verified setup uses local Mailpit and the default evidence selector. Hosted mail, externally accessible routing, backup restoration, and this Caddy configuration require separate verification before use.

## Production credential checklist

Use a separate staging environment with synthetic reports to verify providers before sending any patient data. Store service credentials in the host's secret manager. The React app uses same-origin API routes and needs no provider keys.

| Service | Where to get credentials | Current integration |
| --- | --- | --- |
| Model provider | Check Gemini key access in [Google AI Studio](https://aistudio.google.com/apikey), or create a key in the [Groq Console](https://console.groq.com/keys) for synthetic evaluation. For real records, verify the chosen provider, service terms, region, and data handling. [Google Cloud healthcare compliance](https://docs.cloud.google.com/docs/security/compliance/hipaa) | Gemini and Groq adapters support staged generation and document analysis. Live provider acceptance is tracked in the validation guide. |
| PostgreSQL and pgvector | Get the PostgreSQL connection details in the provider's Connect screen. Use separate migration and least-privilege runtime database roles. [Supabase connection options](https://supabase.com/docs/guides/database/connecting-to-postgres) · [pgvector](https://supabase.com/docs/guides/ai/vector-columns) | Supabase staging uses the optional Compose override. The private schema, migrations, restricted runtime role, and vector index were verified. |
| Redis | Get the endpoint, port, username and password from your database's configuration. Use private networking and TLS for managed infrastructure. [Redis Cloud connection guide](https://redis.io/docs/latest/operate/rc/databases/connect/) | The API and Celery use Redis. Verify certificate and broker settings in staging. |
| Brevo | Create a server-side key, verify a sender address, and authorize the deployment's egress IP if IP blocking is enabled. [Brevo transactional email API](https://developers.brevo.com/reference/send-transac-email) | Set `EMAIL_PROVIDER=brevo`, `BREVO_API_KEY` and `BREVO_FROM_EMAIL`. `BREVO_SANDBOX=1` validates API requests without sending email. Local signup defaults to Mailpit. |
| Original files | Create a private bucket and configure a server-only Storage key. [Supabase bucket access](https://supabase.com/docs/guides/storage/buckets/fundamentals) | The app defaults to a persistent volume. `STORAGE_BACKEND=supabase` needs `SUPABASE_URL`, `SUPABASE_STORAGE_BUCKET`, and `SUPABASE_STORAGE_KEY`. The adapter checks that the configured bucket is private. Its live check is pending credentials. |
| App signing secret | Generate a unique random secret for each environment and store it with the backend configuration. | The API uses `SECRET_KEY` to sign sessions and protect verification challenges. |

For model integration, evaluate an approved multimodal model on synthetic **written reports** and source-linked document questions. Google's Gemini Developer API terms prohibit clinical practice and medical advice and warn against submitting sensitive information to unpaid services. Verify the terms for the actual service and use case before production. Keep raw scan interpretation outside the document assistant. Benchmark citation quality, exact values and units, appropriate abstention, latency, and cost before selecting a model. [Gemini API terms](https://aistudio.google.com/docs/terms).

## Synthetic AI staging

Use a separate Compose project with new volumes. Set `AI_SYNTHETIC_STAGING=1` only for a project that contains generated test documents and test accounts. Leave it off for shared or real-data environments. Keep provider keys in the private root environment or the deployment secret manager.

- For Gemini, set `AI_PROVIDER=gemini`, `GEMINI_API_KEY`, `GEMINI_CHAT_MODEL` and `GEMINI_DOCUMENT_MODEL`.
- For Groq, set `AI_PROVIDER=groq` and `GROQ_API_KEY`. `openai/gpt-oss-20b` and the vision preview `qwen/qwen3.8-27b` passed synthetic staging probes. Groq's path renders up to three scanned PDF pages as images and preserves parser text for other pages. Verify model availability and quota for your account. [Groq vision](https://console.groq.com/docs/vision).
- Set `RAG_MODEL_URL` to the Ollama endpoint, `SEMANTIC_MODEL` to an installed 384-dimensional model such as `all-minilm:22m`, and `SEMANTIC_MODEL_REVISION` to the matching full digest in Ollama's `/api/tags`. The API checks the digest before embedding. Run the reindex as a deployment step under the migration role, with those variables available to the one-off container.

```sh
docker compose up -d --build
docker compose run --rm --no-deps -e RAG_MODEL_URL -e SEMANTIC_MODEL -e SEMANTIC_MODEL_REVISION migrate python -m server.foundation.semantic
```

Export the three variables in the shell for this command. It adds trained vectors without mixing them with the previous index. New reports receive the configured vectors from the worker. Re-run the command to backfill rows after an embedding outage or a model change.

For managed PostgreSQL, configure both URL variables with TLS and use `docker compose -f compose.yaml -f compose.supabase.yaml up -d --build api worker scheduler` in an isolated deployment. Use the direct connection or the session pooler. Before applying migrations to Supabase, provision the `vitaai` schema outside the exposed Data API schemas, install pgvector in `extensions`, give the migration role app schema ownership, and give the runtime role schema usage and the required data privileges. The override selects `vitaai` before `extensions` for migration and runtime. Start with an empty synthetic deployment and only select Supabase Storage when the bucket and credentials are ready. MCP login authorizes administrative tooling separately from the application connection. [Supabase database connections](https://supabase.com/docs/guides/database/connecting-to-postgres) · [Data API access controls](https://supabase.com/docs/guides/api/securing-your-api).
