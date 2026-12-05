"""Generate synthetic fixtures with no real reports or external datasets."""

import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from zlib import compress


def pdf(objects: list[bytes]) -> bytes:
    data = b"%PDF-1.4\n"
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data += f"{index} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(data)
    data += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    data += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    return data + f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()


def stream(data: bytes, options: bytes = b"") -> bytes:
    return b"<< /Length %d %s >>\nstream\n%s\nendstream" % (len(data), options, data)


def report_pdf() -> bytes:
    lines = (
        b"Synthetic Laboratory Report",
        b"Report date: 2026-01-15",
        b"Test | Result | Unit | Reference",
        b"Demo analyte | 01.20 | mg/dL | 1.0 - 2.0",
    )
    content = b"BT /F1 16 Tf 36 740 Td " + b" 0 -26 Td ".join(b"(" + line + b") Tj" for line in lines) + b" ET"
    return pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
        stream(content),
    ])


def raster_reports() -> tuple[bytes, bytes, bytes]:
    with TemporaryDirectory() as folder:
        source = Path(folder) / "synthetic.pdf"
        source.write_bytes(report_pdf())
        prefix = Path(folder) / "raster"
        command = ["pdftoppm", "-scale-to", "1600", "-singlefile"]
        for options in ([], ["-png"], ["-jpeg"]):
            subprocess.run([*command, *options, str(source), str(prefix)], check=True, timeout=15)
        png = prefix.with_suffix(".png").read_bytes()
        jpeg = prefix.with_suffix(".jpg").read_bytes()
        ppm = prefix.with_suffix(".ppm").read_bytes()
    header = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\n", ppm)
    width, height = map(int, header.groups())
    image = stream(
        compress(ppm[header.end():]),
        b"/Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB "
        b"/BitsPerComponent 8 /Filter /FlateDecode" % (width, height),
    )
    scanned = pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /XObject << /Scan 4 0 R >> >> /Contents 5 0 R >>",
        image,
        stream(b"q 612 0 0 792 0 0 cm /Scan Do Q"),
    ])
    return scanned, png, jpeg
