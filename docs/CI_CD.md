# GitHub checks and Render deployment

Development happens on `vitaai-v2`. Public deployment tracks `main`.

1. Push a feature change: GitHub Actions runs **Verify VitaAI**.
2. Open a pull request into `main`: the same checks run for review.
3. Merge after checks pass: GitHub runs the workflow for the new `main` commit.
4. Render's **After CI Checks Pass** setting waits for that commit's checks.
5. Render builds `Dockerfile.render`, starts the new version and checks
   `/api/ready` before considering it healthy.

The Blueprint declares `branch: main` and `autoDeployTrigger: checksPass`.
The GitHub connection supplies deployment integration: no custom deploy webhook,
Render API token or production API keys in GitHub Actions are required.
See [Render's CI integration](https://render.com/docs/deploys#integrating-with-ci).

## What GitHub verifies

The backend job installs pinned runtime and development requirements, runs
`pip check` and Pytest, then starts a disposable Postgres/Redis/Mailpit/worker/API
stack. Its synthetic integration check covers upload, parsing, retrieval, chat,
source ownership and deletion. This stack explicitly uses extractive mode;
agent model behavior is tested with mocks. It does not spend Gemini credits or
connect to the production Supabase database.

The client job builds React and the combined Render image, then checks synthetic
TXT/PDF/image uploads with its embedded dispatcher in a 512 MB offline container.
Model/mail/Redis are disabled or explicit test doubles in that offline probe.

Regenerate the test lock whenever runtime dependencies change:

```sh
uv --no-cache pip compile --universal --python-version 3.12 server/requirements-dev.in -o server/requirements-dev.txt
```

Both requirement files are installed in CI so a stale development lock cannot
silently omit new application dependencies. Conflicting pins fail installation.

## Existing cloud connections

Keep the prepared server credentials in the Render web service's environment.
Supabase provides the existing database, public knowledge/vector index and
private originals bucket. Render Key Value provides rate limiting. Gemini
provides hosted AI/embeddings and Brevo sends verification codes over HTTPS.
Neither Pinecone nor another database is required.

Supabase migrations through `0013` are already applied for the current feature
set. CI tests migrations on disposable data; it never applies them to Supabase.
Future database changes need a controlled migration before deploying code that
requires them. Never supply the database-owner migration credential to the web
service merely to make deployments automatic.

## First hosted verification

- `/api/ready`: database and Redis connectivity. This does not check all providers.
- `/api/runtime`: configured provider/model/storage metadata; no credentials.
- **Try demo**: report metrics, trends and readable summary/history.
- Open/download one sample report: private Storage access through the API.
- Ask a small demo question: live Gemini behavior, billed separately if applicable.
- Register using your own inbox: actual Brevo delivery. If Brevo rejects the
  server IP, authorize the exact outbound addresses shown by the Render service.

If checks fail, open GitHub **Actions → Verify VitaAI → failed job**. Render should
keep the previous version while the new commit is blocked. Fix the failure and
merge the correction; avoid bypassing the gate with a manual deploy. A green
Vercel status is separate from this app's GitHub backend and Render checks.
