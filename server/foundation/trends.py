"""Comparable, dated results only; no clinical risk scores or inferred diagnoses."""
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from collections import defaultdict
from sqlalchemy import select
from .models import Document, DocumentPage, LabResult, PatientProfile
from .normalization import normalize, report_day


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
            day = report_day(doc.report_date)
            if not day: raise ValueError()
            raw = str(value.get("value", ""))
            if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", raw): raise ValueError()
            normalized = normalize(value)
            number = normalized["numeric"]
            if number is None: raise ValueError()
            if lab.uncertain and not lab.correction: raise ValueError()
            unit = normalized["unit"]
            if not unit: raise ValueError()
        except (ValueError, InvalidOperation):
            excluded += 1
            continue
        name = normalized["name"]
        groups[(name, unit, normalized["specimen"], normalized["context"])].append({"date": day, "value": raw, "numeric": number, "canonical_value": normalized["canonical_value"],
            "original_unit": value.get("unit"),
            "reference": value.get("reference"), "flag": value.get("range_flag"),
            "document_id": str(doc.id), "filename": doc.filename, "page": page})
    result = []
    for (name, unit, specimen, context), points in sorted(groups.items()):
        points.sort(key=lambda p: (p["date"],p["document_id"]))
        delta = float(Decimal(str(points[-1]["numeric"])) - Decimal(str(points[0]["numeric"])))
        recent_delta=float(Decimal(str(points[-1]["numeric"]))-Decimal(str(points[-2]["numeric"]))) if len(points)>1 else None
        result.append({"recent_change":recent_delta, "previous_value":points[-2]["canonical_value"] if len(points)>1 else None,"name": name, "unit": unit, "specimen": specimen, "context": context,
                       "change": delta, "percentage_change": round(100*delta/points[0]["numeric"],2) if points[0]["numeric"] else None, "direction": "increased" if delta > 0 else "decreased" if delta < 0 else "unchanged", "points": points})
    return {"series": result, "excluded": excluded}
