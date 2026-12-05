"""Time the local parser on four generated versions of the same synthetic report."""

from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from server.foundation.extraction import extract_document
from server.tests.document_fixtures import raster_reports, report_pdf


def main():
    scanned, png, jpeg = raster_reports()
    cases = (
        ("text.pdf", "application/pdf", report_pdf()),
        ("scan.pdf", "application/pdf", scanned),
        ("image.png", "image/png", png),
        ("image.jpg", "image/jpeg", jpeg),
    )
    with TemporaryDirectory() as folder:
        for filename, media_type, data in cases:
            path = Path(folder) / filename
            path.write_bytes(data)
            start = perf_counter()
            result = extract_document(path, media_type)
            elapsed_ms = round((perf_counter() - start) * 1_000)
            exact = any(
                field["name"] == "Demo analyte" and field["value"] == "01.20"
                and field["unit"] == "mg/dL" and field["reference"] == "1.0 - 2.0"
                for _, _, field, _ in result.results
            )
            print(
                f"{filename}: {elapsed_ms} ms, method={result.pages[0].method}, "
                f"exact_lab_fields={exact}, needs_review={result.needs_review}"
            )


if __name__ == "__main__":
    main()
