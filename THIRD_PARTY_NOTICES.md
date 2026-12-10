# Third-party notices

## Health Assistant

The explicit alias/conversion approach in `server/foundation/normalization.py` is adapted from Health Assistant's `backend/app/services/biomarkers/unit_conversion.py`, revision `4e4844ec433aad70b50c90dc9ecc110cc8b54055`.

Copyright 2026 Ilias Chatzopoulos (constLiakos).
This product includes software developed by Ilias Chatzopoulos (constLiakos).
Source: https://github.com/health-assistant-io/health-assistant
Website: https://health-assistant.io
Licensed under Apache License 2.0; see `licenses/health-assistant-Apache-2.0.txt`.

VitaAI modifications: Decimal arithmetic; strict dimensional unit aliases; analyte-scoped conversions; no telemetry, FHIR or tenant dependency; unknown and ambiguous units remain unconverted. No upstream terminology catalogs or artwork are included.

OpenMed and MedRAG informed interaction/architecture research. Their application code is not incorporated. LangGraph and other installed libraries retain their respective package licenses.


## MIMIC-IV Clinical Database Demo

The optional private demo extract contains information from MIMIC-IV Clinical Database Demo v2.2, made available under the Open Database License (ODbL) v1.0. Attribution: Johnson, A., Bulgarelli, L., Pollard, T., Horng, S., Celi, L. A., & Mark, R. (2023), PhysioNet, https://doi.org/10.13026/dp1f-ex47.

Dataset and license: https://physionet.org/content/mimic-iv-demo/2.2/ and https://physionet.org/content/mimic-iv-demo/view-license/2.2/. The preparation script selects one deidentified subject, preserves source values, units, reference bounds and shifted dates, and reformats selected records. Raw/downloaded/derived patient data and AI payloads remain outside Git. Applicable attribution, notices and derivative-database requirements must accompany a publicly distributed extract. This license does not change the application code's license.
