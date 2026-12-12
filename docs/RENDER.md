# Render Free demo deployment

This configuration hosts React, FastAPI and a single serial job runner in one
Free web service, with Free Render Key Value for authentication rate limits.
Postgres jobs, profiles, public knowledge and vectors stay in the existing
Supabase database. Original files stay in its private Storage bucket. Gemini
and Brevo are accessed by the server, never by the browser.

This is an educational demo, not a clinically validated service. Free Render
services sleep after 15 idle minutes and can restart at any time. Background
processing pauses while asleep; requests wake the service. Do not use artificial
keep-alive traffic. Gemini has its own billing, independent of hosting quotas.
See [Render Free](https://render.com/docs/free).

## Initial deployment

1. Sign in to Render using GitHub. Select **New → Blueprint** and connect
   `PRANEETH-BADETI/Medical-Assistant-Chatbot`. If missing, grant the Render GitHub
   app access to this repository only.
2. After merging the reviewed `vitaai-v2` pull request into `main`, select branch **main**, Blueprint path **render.yaml**, and name the
   Blueprint `vitaai`. Keep the repository root as the build context.
3. The preview must list exactly `vitaai-demo` (Free web service) and
   `vitaai-rate-limits` (Free Key Value), both Singapore. No paid workers,
   databases, disks or workspace upgrades are needed. Names can be adjusted if
   already taken, keeping the `fromService` reference consistent.
4. Fill the prompted server environment variables from the corresponding
   ignored local `.env` entries. A private deployment-specific copy may be
   prepared locally; it must never be committed or pasted into a public issue.
   The required entries are listed below. The Blueprint supplies non-secret
   runtime settings and the internal Redis connection automatically.
5. Click **Deploy Blueprint**. Initial builds install Python, Node and OCR tools.
   Open the web service Events/Logs and wait for a successful deployment.
6. Open the assigned `https://…onrender.com` address. No custom domain or separate
   frontend deployment is needed. `CLIENT_ORIGIN` is derived from Render's
   `RENDER_EXTERNAL_URL`; do not copy the localhost origin into Render.

| Server setting | Existing value to supply |
| --- | --- |
| `DATABASE_URL` | Restricted runtime-role Supabase pooler URL, with SSL and port 5432 (session pooler) |
| `SECRET_KEY` | Existing server signing key when sharing the existing demo database |
| `SUPABASE_URL` | Existing project URL |
| `SUPABASE_STORAGE_BUCKET` | Existing private originals bucket |
| `SUPABASE_STORAGE_KEY` | Existing server-side storage secret |
| `GEMINI_API_KEY` | Existing Google API key |
| `GEMINI_DOCUMENT_MODEL` | Existing configured report model |
| `GEMINI_CHAT_MODEL` | Existing configured answer model |
| `GEMINI_PLANNER_MODEL` | Existing configured planner model |
| `GEMINI_SUMMARY_MODEL` | Existing configured summary model |
| `BREVO_API_KEY` | Existing Brevo server API key |
| `BREVO_FROM_EMAIL` | Existing verified sender address |

The current database must already be migrated through `0013`. This image does
not migrate on startup and does not contain the migration credential. Future
schema changes need a controlled migration step before deploying dependent code.
Do not give the web service `MIGRATION_DATABASE_URL` or the database-owner password.
Do not run the local Celery worker/scheduler against the same demo database while
using the embedded runner. The local Compose runtime remains available unchanged.

## First live checks

- Visit `/api/ready`: expected `{"status":"ready"}`. A 503 indicates database or
  Key Value connectivity; inspect provider settings, not browser API keys.
- Visit `/api/runtime`: expect provider `gemini`, Google embedding model, Supabase
  storage and the configured task models.
- Sign in to the existing demo account and switch profiles. Existing reports,
  trends and public knowledge remain available because they live in Supabase.
- Upload a small synthetic TXT/PDF. Leave the page open and verify processing
  finishes, its summary/results appear and a report question receives a reply.
  This live Gemini check is separate from the offline container smoke test.
- Register a test account using an inbox you control. If Brevo rejects the
  request, open the Render service **Connect → Outbound** information, copy its
  displayed outbound IP addresses/ranges and authorize those exact entries in
  Brevo Security. Do not authorize an arbitrary global range or your laptop IP.
- Delete the synthetic report, wait for a dispatcher cycle, and confirm the
  original is unavailable. Refresh a nested frontend page to check SPA routing.

## CI/CD

See [the CI/CD walkthrough](CI_CD.md) for the checks, keys and cloud-verification steps.

The Blueprint tracks `main` and selects `autoDeployTrigger: checksPass`. Pull requests
targeting `main` and pushes to `main` or `vitaai-v2` run GitHub Actions. Merge the
reviewed feature branch into `main`; Render deploys that main commit after its checks pass. The workflow tests the
backend, builds the frontend and Render image, and performs offline synthetic
uploads in a 512 MB container. Initial Blueprint creation also runs its first
build. See [Render's CI integration](https://render.com/docs/deploys#integrating-with-ci).

Production deployments use `main`; feature-branch pushes do not deploy. If an
existing Render Blueprint was created from `vitaai-v2`, update its linked branch
and the web service branch to `main` after merging. Runtime keys belong in Render environment
settings. They are not needed in GitHub Actions and must not be added to Git.

## Runtime trade-offs and troubleshooting

`JOB_RUNNER=embedded` starts one daemon thread within one Uvicorn process. It
polls Postgres every five seconds, processes one report then one health insight,
and purges soft-deleted originals. Existing database claims and attempt tokens
recover interrupted processing after leases expire; retries are bounded. This
mode does not publish jobs to Redis or require Celery beat. Redis remains
necessary for authentication rate limiting, and its free ephemeral state is not
used as the durable job queue.

Keep **one instance / one Uvicorn worker**. No local model weights are installed.
The 512 MB limit and shared CPU are suitable only for small demo workloads;
offline sample checks do not prove capacity for every multipage scan or multiple
simultaneous users. The existing CPU, input-size, parser and provider timeouts
remain enforced. An interrupted model call may still have provider billing.

- Build failure: verify branch, root context and `Dockerfile.render` path.
- Startup origin error: remove a copied `CLIENT_ORIGIN`, or set it exactly to the
  assigned HTTPS Render URL without a trailing slash.
- Storage startup error: use `STORAGE_BACKEND=supabase` and the existing private
  bucket/server credential; ephemeral local originals are deliberately rejected.
- Jobs remain queued: inspect web-service logs and `JOB_RUNNER=embedded`; allow
  time for an interrupted lease to expire. Sleep pauses processing.
- Out-of-memory restart or repeated parser timeout: inspect the offending
  report; free-tier capacity has not been established for arbitrary scans.
- Missing email: check Brevo authorized outbound IPs, sender and delivery logs.
- AI unavailable: inspect Gemini key, selected model access, quota and billing.
  The application spending cap remains disabled per the owner's instruction.

No public deployment or live mail/model test is implied by a local build passing.

## Public Try demo access

The sign-in page offers **Try demo**, without email/password or registration.
It opens the one trusted profile marked `mimic-iv-demo/2.2` containing analyzed
documents. Only trusted import/setup code sets that provenance marker; regular
profile editing cannot set it. If no eligible profile exists or multiple profiles
match, demo entry fails closed. No account password is embedded in the frontend
or required as an additional Render environment variable.

Visitors can explore reports, results, trends, timeline and saved summaries, and
ask the existing assistant about the sample records. Each browser receives an
opaque session and isolated conversation history. The source account's other
profiles, identity and private conversations are inaccessible. Report/profile
mutations and health-artifact writes are rejected server-side. Ordinary uploads
and report edits are also blocked for the source account within this marked
sample profile, so it cannot accidentally publish a new private upload. Visitors may
delete their own demo chats. Demo chats are removed on logout and expired demo
sessions are pruned by the runner after 24 hours. Regular account sessions retain
their existing behavior. Demo chat requests have a three-per-minute visitor rate
limit; this does not re-enable the owner's removed AI spending cap.

A small Overview-only source note links to MIMIC-IV Demo v2.2 on PhysioNet and
explains deidentification, shifted dates and reformatted reports. It is not shown
as a banner on every page. Migration `0013_demo_sessions` must precede deployment
of this feature; it adds nullable session/profile and chat/session links without
changing existing reports. The developer's local checks do not establish a live
hosted Gemini answer-quality result.
