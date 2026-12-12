# VitaAI health intelligence

React calls the same-origin FastAPI API. Account ownership and the explicitly selected patient profile are enforced in queries, file access and citation resolution. Each account may hold up to ten isolated profiles. PostgreSQL/pgvector and private originals use Supabase; Redis carries Celery work. Uploads never enter the global reference corpus.

## Document analysis

Upload ? signature/type validation ? private original ? durable processing job ? native text/OCR ? configured multimodal AI ? typed analysis and clinical events ? source validation ? stored summary/results/index ? queued health insight. TXT supports native UTF-8 text. Original values, units, printed intervals and source pages are retained. Range flags are calculated from printed intervals. Optional corrections increment versions and invalidate affected derived content.

Normalization uses a small reviewed alias catalog and explicit unit conversions. Unknown units, specimen differences, contextual differences, ambiguous dates, comparators and uncertain values are kept separate or excluded from numeric trends. This is not a complete LOINC/UCUM implementation.

## Conversation graph

LangGraph runs decide ? execute typed application tools ? optionally decide again ? answer. The model chooses history, private record search, latest results, biomarker history/comparison, care episodes, medications, recorded follow-ups and medical-reference retrieval. All tools bind the authenticated account; the model cannot supply another account ID. Up to six tool executions and two planning passes are allowed. Recent conversation context and a bounded report inventory support everyday terminology and topic changes.

This uses schema-validated model-selected tool requests, not the provider's native function-calling protocol. There is no mid-turn graph checkpoint store. Persisted conversation messages, source fingerprints and citations support later retrieval and invalidation. Answer numbers and source IDs are checked against evidence, including equivalent numeric/date display and supported trend calculations. These checks do not establish clinical correctness.

## Knowledge and model stages

Document analysis, chat and embeddings are separately configurable. Gemini 3.5 Flash-Lite handles planning/document transcription and Gemini 3.6 Flash handles answers/summaries. Google gemini-embedding-001 supplies normalized 768-dimensional retrieval vectors, with distinct query/document task types. The pinned local MiniLM adapter remains optional. The current public reference corpus contains 3,308 indexed passages across 1,024 source URLs, chiefly NLM MedlinePlus summaries. It was ingested separately from patient records. There is no live PubMed, WHO or CDC browsing tool in the application. When retrieved references are insufficient, model general education is labeled as lacking verified references; fabricated citations are not supplied.

## Derived patient content

Versioned patient artifacts persist automatic health updates, patient-confirmed follow-ups, proposed/confirmed episode groups and visit briefs. Insight work uses a database-backed queue with leases and bounded recovery. Source digests stale old content after corrections, additions or deletion. Visit briefs reuse an up-to-date stored insight and add recorded history, measurements, patient questions and source filenames before PDF export. Proposed episode associations require patient review and are not diagnoses.

## Cost and deployment boundaries

A shared database ledger reserves a conservative maximum dollar cost before paid generation and Google embeddings. Missing budget configuration denies paid calls. Generation uses exact input counting and fixed maximum output; embedding counting includes per-item padding. Reservations are not actual billed usage and are never automatically refunded or reset. A separate call ceiling protects synthetic testing. Failed quota checks do not trigger endless retries.

The system remains an educational demonstration using synthetic data and an explicitly authorized deidentified MIMIC-IV demo extract. Raw scan diagnosis, prescribing, clinical validation, public hosting, operational capacity and disaster recovery are outside the verified result. See VALIDATION.md for observed failures and test limits, and THIRD_PARTY_NOTICES.md for adapted code attribution.


## Development provider and interface

The Ollama adapter implements the same typed generation contract as Gemini and Groq, including text/images and local Pydantic validation. Chat, report analysis and automatic insights therefore exercise the existing graph and persistence paths. Embedding weights/index identity are retained. Local provider failures do not trigger paid fallback; the Gemini ledger remains unchanged. Native local generation uses a longer bounded deadline and worker leases than hosted requests.

The revised interface takes structural inspiration from Function Health's results-first presentation and Oura's current-versus-longitudinal views. VitaAI uses original components and styling: a compact workspace bar, quiet navigation, dated health update, source-linked measurement cards, a biomarker explorer, records and visit preparation. No branding, artwork or product code was copied. Background data refresh retains visible results rather than making whole dashboard sections disappear.

For CPU development, local chat uses one planning pass, compact observations and bounded source text. Broad history retrieval selects recent and early records; it does not place every report in the prompt. Clinical events are explicit local document-schema fields. Strong printed titles distinguish history, laboratory, procedure and cardiology records. Native pipe tables can include a fifth flag column; qualitative results retain their text and do not receive numeric range judgments.

The chat graph releases read transactions before inference. Before saving, it rechecks source visibility/fingerprints and locks the conversation again. If another turn advanced the conversation during generation, the request returns 409 instead of saving an answer based on stale context. A model response remains untrusted: schema/number/citation checks cannot establish semantic or clinical correctness. The synthetic-history evaluation found reasoning errors in the small local model; see VALIDATION.md.

Source rechecks and stored-chat citation reads use bounded batches; private parent documents are locked in a consistent order before fresh reads. Local prompt citation IDs are sequential and mapped back to the original sources. A local numeric-validation failure can trigger one correction using the same owned sources and remaining deadline; invalid revisions still fail. Hosted count-unit failures may receive one bounded rewrite under the same deadline and spending allowance; unsupported units must be corrected, omitted or described as uncertain, and the revised answer passes the same validation.

Broad local summaries supply current lab readings alongside recent clinical notes and recorded history. Older readings remain available through comparison tools. The planner receives actual measurement names and a latest-report-date anchor. Private report search uses the configured trained embedding, as public-reference search already did. Local health-update inputs use compact integer source links instead of repeated document UUIDs to fit the context window. These controls improve grounding and resource use; they are not semantic medical verification.

Browser sign-in uses a random opaque HttpOnly, SameSite=Strict cookie. Only its SHA-256 digest is stored in `vitaai_browser_sessions`; there is no server-side age limit. Browser retention is requested for 400 days, subject to browser policy. Refresh restores the account through `/auth/me`. Sign-out deletes the row and cookie; re-login rotates the current browser session. Disabled accounts are checked on every private request. Cookie-authenticated writes require the exact configured Origin to prevent cross-origin mutations. HTTPS origins select Secure cookies. The separate API bearer-token endpoint keeps its existing expiry/claim checks; browser persistence does not make those tokens indefinite.

The hosted Compose override keeps API, Redis and embeddings private. A multi-stage frontend image builds React without backend secrets and uses Caddy for SPA routes, `/api` prefix stripping and HTTPS. The existing Supabase override supplies runtime database/storage; migrations remain a separate service. See HOSTING.md for explicit model-budget and external acceptance blockers.

Gemini stages can use different model IDs: `GEMINI_PLANNER_MODEL` handles tool planning, greetings and a bounded citation-only repair for unsupported numbers; `GEMINI_CHAT_MODEL` produces patient answers and count-unit rewrites; `GEMINI_DOCUMENT_MODEL` extracts report facts; `GEMINI_SUMMARY_MODEL` generates saved updates/uncached briefs. Citation-only repair cannot rewrite an answer and must pass the original validation afterward. Comparisons can link up to eight supplied sources per hosted paragraph. Scientific count expressions are checked as whole value/unit pairs. Exact equivalents such as `112 10^3/uL`, `112 thousand per microliter` and `112,000 per microliter` are accepted from the cited structured value or adjacent value/unit in a report passage, including mixed citations. Corrected structured values supersede their original OCR text. Unknown exponents and unverified conversions still fail.

Broad summaries provide recent report passages plus structured latest measurements for both cloud and local providers. Context is shared across selected tools so one large result cannot occupy every source slot. Planning follow-ups receive coverage previews, not duplicated full report/event arrays; synthesis receives numbered evidence and compact dated observations. Exact record-anchor dates can explain that an older test is not recent without becoming an allow-list for arbitrary measurement values. Prompts distinguish positive test findings from symptom causation and avoid treating an unremarkable ECG as proof that all heart disease is excluded. These checks improve provenance and reliability, not clinical validity.

Summary prompts no longer treat earlier AI summaries as primary evidence. They use recorded results (including qualitative positives/negatives), extracted findings, dated events and normalized measurements with units. This avoids recycling unsupported prose, but extraction semantics still need evaluation. Administrative labels are removed from saved clinical-event read models, and dashboard history keeps the newest exact duplicate mention. HTTP loopback aliases are accepted only at the configured development port; production origin matching remains exact.


## Patient profile boundary

The browser sends `X-Profile-ID` on authenticated API requests and retains only the selected identifier in tab session storage. The server verifies account ownership and an active profile before setting request-local SQLAlchemy session scope. Shared ORM criteria filter documents, patient profiles, conversations and artifacts, including aggregate subqueries. Writes assign the selected profile; background insight work carries its original profile explicitly. A model cannot choose another profile. Missing headers select the oldest active profile for compatible API scripts.

Migration 0010 backfills existing chats/artifacts to the original profile; migration 0011 permits model-tagged vector dimensions during reindexing, and 0012 retains import provenance independently of profile names. Deleting a profile removes its conversations/artifacts, marks originals for the existing purge worker and denies future access. The final active profile cannot be removed. Profile switching remounts patient screens and leaves authentication unchanged. There is no automatic identity matching from report names: users must choose the intended profile before upload.

Reindexing is explicit and resumable. Public references are indexed separately; the private CLI requires a profile identifier. Retrieval compares only vectors carrying the selected model tag, uses a dimension-safe SQL CASE during transition, and reranks the fused shortlist using stored cosine similarity plus bounded lexical/title coverage. It performs no second embedding call for reranking.


Application spending limits are optional: `AI_SPENDING_CAP_ENABLED=0` explicitly disables both the shared dollar ceiling and call ceiling. The current local configuration uses this setting at the owner's request. Historical ledger entries are retained. With the default `1`, budget configuration and the existing durable ceiling are enforced. Provider billing, quotas, request size limits and answer validation remain separate. No automatic paid tests are implied by disabling the cap.
