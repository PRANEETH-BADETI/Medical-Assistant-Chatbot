"""Comparable, dated results only; no clinical risk scores or inferred diagnoses."""
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from collections import defaultdict
from sqlalchemy import select
from .models import Document, DocumentPage, LabResult, PatientProfile

ALIASES = {"hemoglobin hb": "Hemoglobin", "hemoglobin": "Hemoglobin", "hb": "Hemoglobin",
           "platelet count": "Platelets", "platelets": "Platelets", "plt": "Platelets",
           "c reactive protein": "CRP", "crp": "CRP", "hba1c": "HbA1c",
           "glycated hemoglobin": "HbA1c", "fasting blood glucose": "Fasting glucose",
           "fasting glucose": "Fasting glucose"}

def series(db, account_id):
    rows = db.execute(select(LabResult, DocumentPage.number, Document).join(DocumentPage,
        LabResult.page_id == DocumentPage.id).join(Document, DocumentPage.document_id == Document.id)
        .join(PatientProfile, Document.patient_id == PatientProfile.id).where(
        PatientProfile.account_id == account_id, Document.deleted_at.is_(None),
        Document.status.in_(("ready", "needs_review")))).all()
    groups = defaultdict(list)
    excluded = 0
    for lab, page, doc in rows:
        value = lab.correction or lab.extracted
        try:
            day = date.fromisoformat((doc.report_date or "")[:10]).isoformat()
            raw = str(value.get("value", ""))
            if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", raw): raise ValueError()
            number = float(Decimal(raw))
            if lab.uncertain and not lab.correction: raise ValueError()
            unit = (value.get("unit") or "").strip()
            if not unit: raise ValueError()
        except (ValueError, InvalidOperation):
            excluded += 1
            continue
        original = value.get("name", "")
        key = re.sub(r"[^a-z0-9]+", " ", original.lower()).strip()
        name = ALIASES.get(key, original)
        groups[(name, unit)].append({"date": day, "value": raw, "numeric": number,
            "reference": value.get("reference"), "flag": value.get("range_flag"),
            "document_id": str(doc.id), "filename": doc.filename, "page": page})
    result = []
    for (name, unit), points in sorted(groups.items()):
        points.sort(key=lambda p: (p["date"],p["document_id"]))
        if len({p["date"] for p in points}) < 2: continue
        delta = points[-1]["numeric"] - points[0]["numeric"]
        result.append({"name": name, "unit": unit, "direction": "increased" if delta > 0 else "decreased" if delta < 0 else "unchanged", "points": points})
    return {"series": result, "excluded": excluded}
