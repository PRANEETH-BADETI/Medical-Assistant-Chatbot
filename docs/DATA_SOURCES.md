# Reference knowledge and demonstration records

## Shared reference knowledge

The shared corpus is stored in Supabase PostgreSQL separately from patient records. It contains 3,308 model-indexed passages across 1,024 source URLs, chiefly public-domain NLM MedlinePlus summaries. Source URLs, publisher and snapshot dates are retained. This is a selected reference collection, not a complete medical encyclopedia or live journal search.

Source: https://medlineplus.gov/xml.html. Reuse policy: https://medlineplus.gov/about/using/usingcontent/. Linked third-party pages/images have their own permissions. Refresh imports deliberately; deployment does not automatically download or embed the corpus again.

## Real, deidentified demonstration history

The optional demonstration profile uses ONE subject from the **MIMIC-IV Clinical Database Demo v2.2**, not the restricted full MIMIC database. The open demo has 100 deidentified patients and structured CSV tables; it excludes free-text clinical notes. Patient identifiers are pseudonyms and dates are shifted consistently. Do not replace shifted dates with invented real-world dates or infer identity.

Source: https://physionet.org/content/mimic-iv-demo/2.2/. DOI: https://doi.org/10.13026/dp1f-ex47. License: https://physionet.org/content/mimic-iv-demo/view-license/2.2/ (ODbL v1.0). Retain attribution, notices and applicable derivative-database sharing requirements when distributing a derived extract. This permission differs from the restricted full MIMIC dataset.

`scripts/prepare_mimic_demo.py` downloads only the open demo, verifies the published SHA-256 checksums and prepares reformatted TXT records. Example:

```powershell
.\.venv\Scripts\python.exe scripts/prepare_mimic_demo.py --subject SELECTED_SUBJECT_ID
```

Outputs default to ignored `docs/private/day20/`; do not commit those patient records or AI payloads. Select a subject after checking repeated measures and encounters. Selection uses evenly spaced/recent panel dates, sparse HbA1c measurements, an actual lipid panel and a recent CRP panel. Within a date, the latest Blood reading per analyte/unit is retained with its original collection timestamp and lab-event ID. These extracts are a subset, not the person's complete history.

Some MIMIC text `value` fields are redacted even when the structured `valuenum` field is populated. In that case, the preparation script uses the recorded numeric column and explicitly states that provenance. It preserves visible comparison operators and never guesses missing values, units or reference bounds. The selected encounter extract contains explicitly recorded diagnosis codes with encounter dates; those dates do not establish disease onset or current medication use.

Documents are clearly labeled **reformatted extracts**, not original hospital report PDFs. They demonstrate source-grounded analysis and trends; they do not establish OCR quality on original hospital scans or clinical validity. The profile carries a server-managed source marker, displayed independently of its editable name. Original source CSVs and the local manifest retain the audit trail.

## Patient profiles and model access

Each account has isolated patient profiles. Choose the profile before uploading; VitaAI does not automatically separate different people based on names in documents. Report access, chats, trends, insights, episodes and visit briefs follow the selected profile. Shared reference knowledge remains global.

Google `gemini-embedding-001` uses 768-dimensional normalized vectors and separate retrieval-query/document tasks. It does not store the vector database; Supabase does. Hosted generation and embeddings require an explicitly configured spending limit and share the durable reservation ledger. Raw/derived MIMIC medical content was sent to Gemini only after explicit content-and-destination authorization. That authorization does not cover other people's records or a clinical deployment.


Application spending limits are optional: `AI_SPENDING_CAP_ENABLED=0` explicitly disables both the shared dollar ceiling and call ceiling. The current local configuration uses this setting at the owner's request. Historical ledger entries are retained. With the default `1`, budget configuration and the existing durable ceiling are enforced. Provider billing, quotas, request size limits and answer validation remain separate. No automatic paid tests are implied by disabling the cap.
