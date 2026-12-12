# Synthetic validation

## Current 3.0 checks (2026-12-06)

- Backend regression suite: 61 passed in 46.06 seconds; one dependency deprecation warning. These are local fixture tests, not clinical validation.
- Frontend production build passed. Browser inspection used the actual port-5173 proxy, not a separate test backend.
- Supabase-backed synthetic history: 33 initial files plus two later files; private cloud originals, dated trends, report summaries and cross-account denial exercised. One initial history-note schema failure was repaired and retried. Some narrative documents retain incomplete structured extraction; no universal extraction accuracy is claimed.
- Live generated questions covered broad personal history, everyday blood-test wording, fever, PET education and later investigation results. A combined browser question failed citation validation; date-format equivalence and blood-panel retrieval were corrected. A subsequent live API answer passed in 6.81 seconds and its persisted response, source links and eight-point chart were then verified in the browser. That exact failed browser question was not rerun after the correction.
- A separate two-report fictional profile verified duplicate upload reuse, account isolation and trend readings. Its generated answer initially failed numeric validation. The latest correction has local regression coverage; that held-out live answer was not rerun.
- A cached visit brief was created in 0.56 seconds without a new generation call; both exported PDF pages were rendered and inspected, and the browser download succeeded. The visit-summary layout was inspected at 390px width.
- The user stopped further paid tests at the existing 96-call ceiling ($0.848916 conservatively reserved of the $1 limit; actual billing was not measured). Automatic episode proposal generation remains unverified in the final live runtime. Broader extraction/retrieval benchmarks, production load, real inbox delivery, public deployment and backup restoration remain unverified.

The remainder of this document records earlier isolated-demo checks, not current 3.0 acceptance claims.

## Earlier architecture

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

## Corrective AI staging

The reference corpus was expanded from nine authored snippets with 3,299 English public-domain summary passages from the MedlinePlus 2026-12-05 health-topic XML. Stored passages retain URLs, publisher and date. The importer is restricted to official dated XML snapshots. Licensing follows the NLM content reuse guidance. This corpus has not undergone broad held-out answer-quality evaluation. [MedlinePlus reuse policy](https://medlineplus.gov/about/using/usingcontent/).

The hosted adapters, multimodal document analysis, and the new health overview are implemented for synthetic staging. A Gemini request received HTTP 402 with depleted prepaid credits. A later Groq test verified model discovery and resolved the HTTP 403 by setting the app's User-Agent. Against the running app, `qwen/qwen3.8-27b` successfully analyzed three synthetic uploads: a native lab PDF, a photographed lab PNG, and a written radiology PDF. `openai/gpt-oss-20b` returned three grounded answers, citing two sources for the lab question, one for radiology, and two for an educational question. The smoke check also exercised report deletion, dashboard changes and isolation. This is a three-document smoke test.

Real PostgreSQL and Ollama were used for a separate eight-question public retrieval probe. The legacy hashed baseline scored 7/8 top-1 and 7/8 recall@3, with a 2.7 ms median. The trained MiniLM hybrid path scored 8/8 on both, with a 64.7 ms median including the local embedding request. This is a small authored comparison, and the latency includes single-machine runtime conditions.

The live, provider-disabled API check confirmed dashboard changes after upload, correction and deletion and checked a second account saw no results. Automated mock tests cover generated citation validation, new numbers, multimodal uncertainty and raw-film behavior, and invalidation of generated text when evidence changes. Those tests do not establish provider availability or accuracy.

Brevo authenticated after the staging egress IP was authorized. The VitaAI email adapter passed a real no-delivery sandbox request against Brevo. The same hosted AI smoke passed against Supabase PostgreSQL over TLS using the restricted runtime role. Alembic reported no new operations, and the hosted database held nine curated passage embeddings. These were observations at that staging milestone; later results below supersede the storage status. Inbox delivery remains unverified.

## Local AI and interface verification: 2026-12-09

The default startup now selects local Ollama generation through the existing LangGraph, document processing and persisted insight paths. This machine uses Gemma 3 4B with a pinned local weight digest, Ollama 0.40.21, and the existing 384-dimensional MiniLM index. There is no paid fallback. The local adapter rejects cloud model aliases and changed revisions. A portable runtime was verified against the official release checksum; downloaded model layers were checked against their manifest SHA256 values. Neither runtime nor weights are committed.

Two fictional CBCs for a separate 55-year-old fixture were sent through the actual port-5173 authenticated upload API: a native PDF and a PNG rendered from a later PDF. Both have saved AI summaries, lab-report classification, analyzed status and three source-linked measurements. The dated platelet readings are 220 and 68 in 10^9/L. The automatic persisted health insight is ready. These are two small documents, not a diverse medical benchmark.

Live failures informed the changes: the small model misclassified CBCs as radiology, a valid summary was lost to literal date/number validation, an insight invented a citation ID, and a chat copied count values with the wrong unit wording. Printed lab titles now constrain classification, numeric formatting equivalence preserves supported summaries, schema citation enums constrain actual source IDs, and unambiguous platelet/WBC count wording is checked against source units. This count-unit check is limited; it does not establish comprehensive semantic or clinical validation.

Full regression command `python -m pytest server/tests -q --tb=short`: 71 passed, one dependency deprecation warning, 71.74 seconds. After the final greeting correction, `python -m pytest server/tests/test_ollama.py -q --tb=short`: 11 passed, one warning, 11.36 seconds. Earlier test-fixture failures (frozen dataclass mutation and a misplaced local import) were corrected before the passing runs. `npm --prefix client run build` passed (322.77 kB JavaScript, 100.75 kB gzip). `scripts/run.ps1` completed with the expected backend build fingerprint, Supabase database/storage, LangGraph and Ollama provider.

The final broad question, "What changed in my blood test?", generated a cited local answer in 67.02 seconds with the 220-to-68 platelet comparison and source units 10^9/L. The browser showed both report citations and its two-point dated trend table/chart. A subsequent greeting originally repeated medical context; the existing AI-generated greeting path is now reused for standalone greetings without patient-history context. A fresh "Hi" sent from the frontend returned a new local-model greeting. The overview was left open showing two analyzed records, six results and the ready AI update. Gemini's ledger remains at 96 calls and $0.848916 maximum reservations against the $1 allowance; this is not actual billed usage.

The redesigned desktop overview was inspected with the supplied fictional 35-report history. A 390-pixel mobile biomarker screen was also inspected without horizontal overflow. Background refresh retains visible data. Browser file selection stalled in the automation tool; no upload was submitted by that action. The two new uploads were completed through the actual authenticated API instead, then their records and values were inspected in the browser. This run does not claim a successful new browser file-picker upload. An earlier milestone did verify browser uploads.

The first cold Gemma greeting took 151.58 seconds; a native-PDF processing job took 117.57 seconds. Earlier local cited answers took approximately 84-85 seconds. These individual CPU observations are not aggregate benchmarks. Startup prewarms the model, keeps it loaded for 30 minutes and uses one document worker. Local episode proposals were empty in this fixture; broader episode quality remains unverified. Public deployment, clinical use, operational capacity, backup restoration and current Brevo inbox delivery remain outside the verified result.

## Broader synthetic-history evaluation

All 35 supplied fictional records were submitted again through the actual port-5173 API. Content deduplication preserved the same 35 records. The evaluation guide was never uploaded. A TXT CBC was also selected, uploaded and opened in the browser: the picker accepted TXT, but a separate frontend extension check had omitted it. That check is corrected.

The initial saved history had 85 results, 18 measurement series and 12 clinical events. Browser inspection checked eight platelet readings, four HbA1c readings, six CRP readings and the report-date timeline. The biomarker screen now distinguishes the latest change from the overall change: a recent rise can coexist with an overall decline and a latest result outside its printed range.

Six representative records received fresh local analysis, spanning TXT, native PDF and an ECG image. Tests exposed dropped five-column text tables, narrative/admin fields counted as laboratory results, omitted clinical-event arrays and inappropriate report categories. Parser/schema corrections were exercised on four affected records. An unchanged, source-validated cached AI extraction was reused to backfill the qualitative TXT result after the final parser correction; that backfill is not a new model success. Full regression: 76 passed, one dependency warning, 99.85 seconds. The client build passed.

Broader local AI quality has **not** passed acceptance. Observed failures include a 360.52-second timeout, citation/number rejections, an HTTP 500 during a long request, historical medication mentions described as current use, and an incorrect inference from a negative test. The latter two can pass numeric checks. A saved analyzed status and passing contract tests therefore do not demonstrate clinical correctness. The graph now releases database transactions during inference and checks concurrent conversation changes before saving; the underlying OperationalError was not conclusively attributed to a specific database timeout. Safe SQLSTATE diagnostics were added.

During testing, a direct Compose rebuild used older environment port settings and temporarily disconnected the preview proxy. The intended port-8013 mapping was restored with `scripts/run.ps1`. Use that startup path for this configured workspace. No paid model tests or public deployment were performed.

Further checks distinguished validation success from answer quality. A revised overview generated but described older measurements as recent. A generated sugar answer mixed unrelated fever findings with old glucose data and an unsupported causal explanation. These are quality failures despite source/number checks. General PET education generated with two retrieved references in 67.72 seconds, a greeting generated in 5.77 seconds, and the urgent-symptom path returned its expected emergency boundary in 0.56 seconds.

The automatic update failed immediately because Ollama returned HTTP 400 for a prompt longer than its context window. This was confirmed from the native error response, rather than inferred from a timeout. Compact source links reduced the measured prompt from 19,180 to 15,875 characters; output bounds were also reduced. This is a resource correction, not a clinical-quality result. HTTP status diagnostics now omit response payloads. Later focused retests are reported separately so earlier failures are not counted as passes.

### Final focused local checks

After the final code changes, `python -m pytest server/tests -q --tb=short` passed 86 tests with one dependency warning in 88.86 seconds. The client build passed (323.33 kB JavaScript, 100.94 kB gzip), and `scripts/run.ps1` verified the running backend fingerprint and intended proxy target. These regression checks include mocked generation contracts; they do not override the following live failures.

Four fresh conversations used the actual authenticated port-5173 API and local Gemma 3 4B:

| Patient request | Result | Seconds |
| --- | --- | ---: |
| Recent health overview and doctor discussion | `invalid_evidence`, unsupported number after one repair | 295.70 |
| Blood-test and recent platelet trend | `invalid_evidence`, unsupported count-unit conversion | 142.67 |
| Sugar history in everyday language | `invalid_evidence`, unsupported number after one repair | 284.45 |
| Missing brain MRI report | `local_ai_unavailable`; native model-list request returned HTTP 500 | 4.34 |

The local model-list endpoint subsequently recovered without a restart. The MRI case did not establish correct missing-report handling. No final personal-answer case passed. Across intermediate builds, 13 distinct scenarios also covered follow-ups, CRP, recorded conditions/medications, stomach/heart reports, pending investigations, medication boundaries, PET education, greetings and urgent symptoms. Earlier generated overview/sugar replies had temporal or causal errors; they are failures, not passes. The four final retests are a separate set and not an aggregate benchmark.

The automatic update now completes and is visible in the browser, but its content fails the manual review: it omits the latest platelet rise and the newer recorded positive parasite result. A negative-test explanation adds an unsupported interpretation. Document summaries can also confuse historical medication with current use or wrongly attribute a finding to a negative test. Schema, citation and number validation do not catch all these errors. Personal answer and summary quality remain acceptance blockers; this local configuration is not ready for clinical use or a production-readiness claim.

Final live inventory: 35 records, 85 extracted results, 19 measurement series, 18 clinical events, no reports processing. The browser showed the final summary, actual failed blood-test reply, conversation headings and exact source-linked platelet history. The latest change was +51 from the prior reading, while the overall change was -140 from the earliest reading; the latest value remained below its printed range. No evaluation guide was uploaded. Only six representative records received fresh local analysis, with four affected records subsequently corrected/reprocessed; not all 35 were regenerated locally.

Generation remained local throughout. The durable Gemini budget ledger was unchanged at 96 calls and 848,916 microdollars of maximum reservations against a 1,000,000-microdollar allowance; these are reservations, not actual billing. No new Brevo delivery test, public deployment or paid provider generation was performed. Raw reports, prompts, answers and the evaluation guide remain outside Git.


## Browser sessions and hosting preparation

Registration now requests password confirmation and rejects mismatches before submission. Browser sign-in uses a revocable HttpOnly, SameSite cookie instead of an in-memory token and fixed 30-minute logout. The server has no browser-session age expiry; requested cookie retention is 400 days, subject to browser limits and clearing. Logout revocation, active-account checks and exact-origin validation for cookie writes are tested. HTTPS cookie flags are checked in an automated test; public TLS was not provisioned. Script/API bearer expiry remains enforced.

Actual port-5173 browser checks observed password-mismatch feedback, successful existing-account login, restoration after refresh, explicit sign-out and signed-out state after another refresh. No new successful registration or Brevo delivery is claimed. The migration ran against configured Supabase through scripts/run.ps1.

The first regression run found one incorrect 403 response for an unauthenticated upload (88 other tests passed). Origin validation was moved after cookie authentication; the focused foundation/document suite then passed 28 tests with one warning in 97.31 seconds. An earlier system-Python attempt failed collection because its FastAPI version did not match the pinned app; the existing repository virtual environment was used thereafter. Final full regression results are recorded below.

The React build passed (323.76 kB JS, 101.02 kB gzip). The new Docker frontend image also built. Hosted Compose configuration validation and Caddy configuration validation passed. A temporary loopback-only gateway served a deep SPA route with HTTP 200 and proxied /api/ready to the actual backend; the container was stopped afterward. DNS, public certificates, server capacity, backup restoration, current Brevo inbox delivery and hosted Gemini quality are still unverified. The existing Gemini test ceiling was not changed and no paid generation was performed. See HOSTING.md for the concrete setup and blockers.

Final regression: .\.venv\Scripts\python.exe -m pytest server/tests -q --tb=short -> 89 passed, one dependency warning, 371.75 seconds. Final scripts/run.ps1 completed; Supabase migration applied and current frontend asset verified. This confirms software checks, not clinical answer quality.

## Gemini stage reconnection: 2026-12-10

The owner authorized extending only the call ceiling to use the remainder of the original $1 allowance. The same durable ledger and dollar limit were retained; prior reservations were not reset. Model metadata discovery confirmed that the configured key could access `gemini-3.5-flash-lite` and `gemini-3.6-flash`. Metadata access alone was not counted as a generation success.

Configured stages use Flash-Lite for report extraction, planning, greetings and one bounded citation-only repair; Flash produces patient answers and saved summaries. Existing 384-dimensional MiniLM embeddings were retained. Startup now honors the configured provider and initializes local embeddings in Gemini mode without warming a local generation model. Both documented loopback hostnames work at the configured HTTP development port; HTTPS production origins still match exactly.

One existing fictional CBC image received fresh multimodal Flash-Lite analysis. Its six measurements and source ranges were retained, its status became analyzed, and its saved explanation described the recorded low hemoglobin, WBC and platelets. Provider generation took 4.093 seconds; the complete worker task took 14.695 seconds. This is one image, not a diverse extraction benchmark. No real patient report was submitted.

The automatic Flash update completed with 23,609 input tokens and 906 reported candidate-output tokens (6.644 seconds for generation; 10.930 seconds for the worker task). It recognized the later recorded P. vivax finding, the platelet low of 61 and subsequent rise to 112, the WBC recovery, and dated CRP changes. Unlike the local result, it retained these key newer findings. The wording still describes liver elevations as temporary without an established later normalization result, and a proposed group title includes an imprecise month span. This is not an unrestricted semantic-quality pass. Other reports retain older cached extraction, including a mislabeled BP finding; not all 35 files were regenerated.

The summary evidence path was corrected: prior AI prose is no longer primary source material for another summary. Prompts now include recorded measurements (including qualitative results), extracted findings, events and normalized dated measurements with units. Administrative identity fields are filtered out of clinical history. These changes do not guarantee that every previously extracted label is correct.

The first new blood-trend question sent through the actual port-5173 API was rejected in 12.53 seconds. Diagnostics exposed a count-unit validator problem: a scientific exponent could be treated as a standalone count. A subsequent retained draft also revealed a genuine missing citation: five dated values were described but only four report sources were linked. Both failures are recorded rather than counted as successful chat replies.

Scientific value/unit pairs are now checked together, including rejection of wrong exponents and invented values. Hosted comparison paragraphs can cite eight supplied sources. One lightweight repair can replace citation arrays only; answer text stays fixed, and ownership, unit and number checks run again. To avoid paying for another full answer, the retained Gemini plan and draft were replayed only after an exact current-evidence equality assertion. A fresh Flash-Lite citation-only call used 8,543 input tokens and 35 candidate-output tokens (1.297 seconds). The real database/API code then saved a generated answer with seven source links, exact dated platelet readings, the recent recovery and the still-below-range qualification. That final check used an in-process ASGI client against real Gemini and the shared Supabase database; it was not a fresh full-generation frontend request. The saved result was subsequently checked through the actual browser. Replayed stages are not new live-model passes.

Software verification: the complete suite passed 100 tests with one dependency warning in 195.02 seconds before the final allowance-message-only change. The focused stage/Ollama checks passed 36 tests in 68.36 seconds; targeted scientific-unit checks passed two tests in 5.05 seconds. Removing prior AI prose initially exposed two missing canonical-unit evidence cases, which were corrected by retaining normalized measurement units; the subsequent checks passed. Restricted-sandbox test processes stalled and were stopped; successful runs used the pinned virtual environment outside that process sandbox. No dependencies were changed.

The React build passed (323.93 kB JS, 101.09 kB gzip). The configured Supabase API/worker/scheduler and Gemini role settings were rebuilt. The browser confirmed loopback sign-in, Cloud AI, 35 reports/85 results, updated recorded history and the saved summary. Public hosting, broad held-out clinical quality, current Brevo delivery, backup restoration and operational capacity remain unverified. The hosting guide describes the concrete next steps. An exhausted AI allowance now has a separate patient-visible message instead of appearing to be an unexplained provider outage.

Final allowance-message/stage/budget regressions: 21 passed, one dependency warning, 44.50 seconds. Final durable ledger: 103 calls and 992,842 microdollars in maximum reservations against the unchanged 1,000,000-microdollar limit. Only the call ceiling was extended to 128; no reset or dollar increase. Paid tests stopped. These totals are not actual billed usage.


## Patient profiles, Google embeddings and MIMIC demo (2026-12-10)

- Final backend suite: **113 passed**, one dependency deprecation warning, **100.95 seconds** (`.\.venv\Scripts\python.exe -m pytest server/tests -q --tb=short`). Frontend production build: 327.07 kB JS / 101.99 kB gzip. `scripts/run.ps1` completed against the actual 5173/8013 Supabase-backed runtime; hosted Compose configuration validation passed. No public hosting was performed.
- Profile tests cover same-account isolation of documents/downloads/jobs, chats, aggregate metrics/history and artifacts; forged/foreign IDs are denied. Actual browser creation/switching showed an empty family profile and preserved the original history. Final API inventories were separate: 35 synthetic reports/85 results; 13 MIMIC records/119 results/16 measurement series/18 events; empty family profile. Profile deletion is covered by backend tests, not a manual destructive browser check. Existing synthetic insight is stale and was not regenerated.
- Google gemini-embedding-001 access and its non-billable countTokens method were verified. All **3,308 public passages** were reindexed at normalized 768 dimensions; the selected MIMIC and known synthetic profile chunks were indexed separately. Other private accounts were not bulk-transmitted. Four exploratory public questions exposed generic-keyword reciprocal-rank fusion errors; stored-vector reranking returned relevant Nuclear Scans, Blood glucose test, CRP test and Kidney Tests topics first on the saved-vector repeat. This is a small development probe, not a held-out retrieval-quality benchmark.
- MIMIC open-demo files were verified against their published SHA-256 manifest. A single deidentified subject was selected for repeated blood/kidney/glucose measures, sparse HbA1c/lipid/CRP readings and three recorded hospital encounters. Reformatted files retain shifted dates, numeric source-column provenance and event identifiers; they are not original hospital PDFs. All **119 final test names, values, units and reference intervals** matched the selected source CSV fields, with zero mismatched reports. This validates the selected import/extraction, not clinical accuracy or hospital-scan OCR.
- The first live pass exposed redacted text `value` fields with populated `valuenum`, an unknown missing-range placeholder and a too-short clinical-event label bound. The derived lab files were corrected to use the recorded numeric column and reprocessed; a longer event label bound fixed the encounter extraction. No patient corrections were replaced. Final **13/13 records analyzed with saved explanations**; no review requirement was suppressed to obtain that result.
- A real browser-submitted HbA1c question generated a fresh Gemini reply with the three correct dated readings and three report citations. The trend disclosure/table and citation-to-report navigation were personally checked. This was not a retained-answer replay. General explanatory advice was labeled as lacking retrieved references in that answer; broad medical reasoning and universal reference coverage remain unvalidated.
- One generated overview had an unsupported anemia-severity phrase. A source check now replaces an unrecorded anemia-severity assessment with its validated generated changes, with regression coverage. The stored overview was revalidated against an unchanged source digest using its retained result, without another paid call. This narrow check is not a complete clinical-claim verifier.
- The owner explicitly approved transmitting only the selected 13 deidentified MIMIC records to Google for analysis, embeddings and demo chat after automatic review initially blocked that transmission. The original ledger was extended to a **$1.50 cumulative ceiling**, preserving prior calls/reservations; call ceiling 512 covers embedding batches. Final observed ledger: **221 calls / $1.487304 maximum-cost reservations**, not actual billed spend. Paid tests stopped. Remaining reservations cannot fund a normal full Flash answer; additional live use needs a separately authorized allowance. Saved results, summaries and trends remain readable. Budget configuration is required for paid generation/embeddings and should remain enabled after deployment.


## Patient-facing overview and history readability

Task prompts now request connected patient-friendly prose and explain abbreviations.
Overview generation returns source-linked history explanations alongside the summary;
original event wording is retained. Deduplication keeps the latest recorded mention.
The scrollable Overview panel supports recorded-priority/recency and newest-first
ordering. Priority uses explicit urgency/advanced-stage wording from the source,
not a new clinical urgency assessment. Timeline reuses these explanations.

The summary validator removes an unsupported severity sentence while retaining
valid surrounding generated prose. Numeric/source checks remain active. Standalone
database tools now register profile filtering through the shared engine factory;
a subprocess regression checks isolation without importing the API entrypoint.

Final regression: 125 passed, one dependency warning, 90.28 seconds. Frontend build
passed (330.64 kB JavaScript, 102.85 kB gzip); API/worker/scheduler images and the Render
image built successfully. Manual checks on the actual local app covered paragraph
summary rendering, six generated history cards, sorting, scrolling, original-wording
expansion and plain-language Timeline entries. These are engineering/readability
checks, not clinical validation or a broad model-quality benchmark.

The authorized demo overview/history was refreshed once from its verified selected
profile and refined with one small wording-only model pass. An initial draft was
rejected before persistence; a standalone-tool profile-filter registration issue
was corrected before the successful refresh. Subsequent validation reused saved
model drafts rather than calling providers again. Existing report extraction and
embeddings were retained. Chat/document prompts changed for future requests, but
all saved report analyses were not regenerated and no fresh live chat benchmark
is claimed. No new database migration or dependencies were required.
