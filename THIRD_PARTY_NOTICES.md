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
