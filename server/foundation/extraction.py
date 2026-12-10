import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from time import monotonic
from typing import Literal, TypedDict


MAX_PAGES = 12
MAX_PAGE_BYTES = 60_000
NUMBER = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)"
VALUE = re.compile(rf"(?:(<=|>=|<|>|≤|≥|=)\s*)?({NUMBER})")
INTERVAL = re.compile(rf"({NUMBER})\s*[-–—]\s*({NUMBER})")
TEXT_VALUES = {"positive", "negative", "reactive", "non-reactive", "detected", "not detected"}
MISSING = {"", "-", "—", "Not recorded", "not recorded"}
REPORT_KINDS = {
    "lab_report": r"\b(?:laboratory report|lab report|laboratory results|complete blood count)\b",
    "prescription": r"\bprescription\b",
    "radiology_report": r"\b(?:radiology report|imaging report)\b",
    "discharge_note": r"\bdischarge (?:summary|note)\b",
    "consultation_note": r"\bconsultation (?:summary|note)\b",
    "procedure_report": r"\b(?:upper gi endoscopy|endoscopy report)\b",
    "cardiology_report": r"\b(?:ecg report|electrocardiogram report)\b",
}

def explicit_lab_title(text):
    return bool(re.search(r'(?im)^\s*(?:complete blood count(?:\s*\(cbc\))?|laboratory (?:report|results))\s*$',text))

def explicit_report_kind(text):
    if explicit_lab_title(text): return 'lab_report'
    for kind, titles in [('consultation_note',r'patient history|blood pressure review|outpatient consultation|clinical review|acute fever review|gastroenterology follow[ -]up'),
                         ('procedure_report',r'upper gi endoscopy|endoscopy report'),
                         ('cardiology_report',r'ecg report|electrocardiogram report')]:
        if re.search(r'(?im)^\s*(?:'+titles+r')\s*$',text): return kind
    return None

def administrative_label(label):
    return re.sub(r'[^a-z0-9]','',label.casefold()) in {
        'patientidentifier','patientname','patientid','name','age','sex','gender',
        'dateofbirth','reportdate','address','uhid','sampleid',
    }

RangeFlag = Literal["below", "above", "within", "unavailable", "indeterminate"]


class LabValues(TypedDict):
    name: str
    value: str
    value_type: Literal["numeric", "text"]
    comparator: str | None
    unit: str | None
    reference: str | None
    range_flag: RangeFlag


class ExtractionError(Exception):
    def __init__(self, code: str, *, retryable: bool = False):
        self.code = code
        self.retryable = retryable
        super().__init__(code)


@dataclass(frozen=True)
class Page:
    number: int
    text: str
    method: str
    uncertain: bool


@dataclass(frozen=True)
class Extraction:
    kind: str
    report_date: str | None
    pages: list[Page]
    results: list[tuple[int, str, LabValues, bool]]
    needs_review: bool
    analysis: dict | None = None


def run_tool(deadline: float, *args: str) -> tuple[str, bool]:
    command = shutil.which(args[0])
    if not command:
        raise ExtractionError("tool_unavailable", retryable=True)
    timeout = min(15, deadline - monotonic())
    if timeout <= 0:
        raise ExtractionError("extraction_timeout", retryable=True)

    options = [command, *args[1:]]
    env = {"LC_ALL": "C", "OMP_THREAD_LIMIT": "1"}
    if os.name == "posix":
        limiter = shutil.which("prlimit")
        if not limiter:
            raise ExtractionError("tool_unavailable", retryable=True)
        options = [limiter, "--cpu=15", "--as=536870912", "--fsize=16777216", "--", *options]
    else:
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]

    with TemporaryFile() as output:
        try:
            subprocess.run(
                options, stdout=output, stderr=subprocess.DEVNULL, timeout=timeout,
                stdin=subprocess.DEVNULL, env=env, check=True,
            )
        except subprocess.TimeoutExpired:
            raise ExtractionError("extraction_timeout", retryable=True) from None
        except subprocess.CalledProcessError:
            raise ExtractionError("unreadable_document") from None
        except OSError:
            raise ExtractionError("tool_unavailable", retryable=True) from None
        output.seek(0)
        raw = output.read(MAX_PAGE_BYTES + 1)
    decoded = raw[:MAX_PAGE_BYTES].decode("utf-8", errors="replace").replace("\x00", "\ufffd")
    return decoded.strip(), len(raw) > MAX_PAGE_BYTES


def ocr_page(path: Path, number: int, deadline: float) -> Page:
    text, _ = run_tool(deadline, "tesseract", str(path), "stdout", "-l", "eng", "--psm", "6")
    return Page(number, text, "ocr", True)


def pdf_pages(path: Path, deadline: float) -> list[Page]:
    metadata, _ = run_tool(deadline, "pdfinfo", str(path))
    count = re.search(r"^Pages:\s+(\d+)\s*$", metadata, re.MULTILINE)
    if not count or int(count[1]) < 1:
        raise ExtractionError("unreadable_document")
    if int(count[1]) > MAX_PAGES:
        raise ExtractionError("page_limit")

    pages = []
    with TemporaryDirectory() as scratch:
        prefix = Path(scratch) / "scan"
        for number in range(1, int(count[1]) + 1):
            selection = ("-f", str(number), "-l", str(number))
            text, truncated = run_tool(
                deadline, "pdftotext", *selection, "-layout", "-enc", "UTF-8", str(path), "-"
            )
            if len(re.findall(r"\w", text)) >= 12:
                pages.append(Page(number, text, "native", truncated or "\ufffd" in text))
            else:
                run_tool(
                    deadline, "pdftoppm", *selection, "-scale-to", "1800",
                    "-singlefile", "-png", str(path), str(prefix),
                )
                recognized = ocr_page(prefix.with_suffix(".png"), number, deadline)
                pages.append(Page(number, recognized.text or text, "ocr", True))
    return pages


def decimal_value(text: str) -> Decimal:
    try:
        return Decimal(text)
    except InvalidOperation:
        raise ValueError("Invalid decimal") from None


def range_flag(value: str, reference: str | None) -> RangeFlag:
    patient = VALUE.fullmatch(value)
    if not patient and value.casefold() in TEXT_VALUES:
        return "unavailable"
    if not reference:
        return "unavailable"
    if not patient or patient[1] not in (None, "="):
        return "indeterminate"
    amount = decimal_value(patient[2])
    interval = INTERVAL.fullmatch(reference)
    if interval:
        lower, upper = map(decimal_value, interval.groups())
        if lower > upper:
            return "indeterminate"
        return "below" if amount < lower else "above" if amount > upper else "within"

    limit = VALUE.fullmatch(reference)
    if limit and limit[1] in ("<", "<=", "≤", ">", ">=", "≥"):
        boundary = decimal_value(limit[2])
        if limit[1] in ("<", "<=", "≤"):
            return "above" if amount > boundary or (amount == boundary and limit[1] == "<") else "within"
        return "below" if amount < boundary or (amount == boundary and limit[1] == ">") else "within"
    return "indeterminate"


def lab_values(name: str, value: str, unit: str | None, reference: str | None) -> LabValues:
    numeric = VALUE.fullmatch(value)
    return {
        "name": name,
        "value": value,
        "value_type": "numeric" if numeric else "text",
        "comparator": numeric[1] if numeric else None,
        "unit": unit,
        "reference": reference,
        "range_flag": range_flag(value, reference),
    }


def lab_rows(page: Page) -> tuple[list[tuple[int, str, LabValues, bool]], bool]:
    rows = []
    ambiguous = False
    lines=page.text.splitlines()
    # A verified table header distinguishes rows from patient/admin pipe fields.
    headers=[i for i,line in enumerate(lines) if re.match(r'^\s*(?:test|test name|analyte)\s*\|\s*(?:result|value)\s*\|\s*unit\s*\|',line,re.I)]
    if headers: lines=lines[headers[0]+1:]
    for source in lines:
        line = source.strip()
        fields = (
            [part.strip() for part in line.split("|")] if "|" in line else re.split(r"\s{2,}", line)
        )
        # A native layout may have an extra flag column. Preserve the row for review.
        if fields[0].casefold() in ("test", "test name", "analyte"):
            continue
        if len(fields) < 3:
            ambiguous |= "|" in line
            continue
        if len(fields) not in (4,5):
            ambiguous |= "|" in line or bool(VALUE.fullmatch(fields[1]))
            continue
        name, value, unit, reference = fields[:4]
        if not name or len(source) > 2000 or any(len(field) > 160 for field in fields):
            ambiguous = True
            continue
        if not VALUE.fullmatch(value) and value.casefold() not in TEXT_VALUES:
            ambiguous = True
            continue
        result = lab_values(
            name, value, None if unit in MISSING else unit, None if reference in MISSING else reference
        )
        uncertain = page.uncertain or result["range_flag"] == "indeterminate"
        rows.append((page.number, source, result, uncertain))
    return rows, ambiguous


def extract_document(path: Path, media_type: str) -> Extraction:
    deadline = monotonic() + 75
    if not path.is_file():
        raise ExtractionError("original_unavailable", retryable=True)
    if media_type == "text/plain":
        text = path.read_text(encoding="utf-8-sig")
        pages = [Page(1, text[:60000], "native", False)]
    elif media_type == "application/pdf":
        pages = pdf_pages(path.resolve(), deadline)
    elif media_type in ("image/jpeg", "image/png"):
        pages = [ocr_page(path.resolve(), 1, deadline)]
    else:
        raise ExtractionError("unsupported_format")
    header = "\n".join(page.text[:500] for page in pages)
    kind = next(
        (item for item, pattern in REPORT_KINDS.items() if re.search(pattern, header, re.I)),
        "unknown",
    )
    if kind=='unknown' and any(re.search(r'(?im)^\s*(?:test|test name|analyte)\s*\|\s*(?:result|value)\s*\|\s*unit\s*\|',page.text) for page in pages):
        kind='lab_report'
    dates = {date.strip() for date in re.findall(r"\breport date[ \t]*:[ \t]*([^\r\n]+)", header, re.I)}
    matched_date = next(iter(dates)) if len(dates) == 1 else ""
    report_date = matched_date if 0 < len(matched_date) <= 40 else None
    results = []
    needs_review = kind == "unknown" or bool(dates and not report_date) or any(page.uncertain for page in pages)
    if kind == "lab_report":
        for page in pages:
            rows, ambiguous = lab_rows(page)
            results.extend(rows)
            needs_review |= ambiguous or any(row[3] for row in rows)
        needs_review |= not results
    return Extraction(kind, report_date, pages, results, needs_review)
