"""Make the committed scanned-page fixtures for the PDF tests (2026-10-19). Development only: needs Pillow, which the app does not.

    python scripts/make_pdf_fixtures.py

Writes tests/fixtures/pdf/:
- scan_page.jpg: a greyscale photograph-like page image of a small balance sheet (the image inside the scanned PDFs);
- scanned_balance_sheet.pdf: one image-only page (no text layer), as a scanner produces;
- mixed_text_and_scan.pdf: page 1 a text profit and loss, page 2 the scanned balance sheet;
- low_quality_scan.pdf: the same page shrunk and blurred until its figures are not reliably legible.
Every figure is synthetic. Expected values for the balance sheet: assets 165,000 = liabilities 70,000 + equity 95,000."""

from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

from PIL import Image, ImageDraw, ImageFilter  # noqa: E402

from pdf_layout_support import BALANCE_ROWS, FIXTURES, PL_ROWS, Page, build_pdf, cells_for  # noqa: E402


def render(rows, scale=2.0) -> Image.Image:
    image = Image.new("L", (1200, 1600), 250)
    draw = ImageDraw.Draw(image)
    y = 60
    for row in rows:
        label, values = row[0], row[1:]
        depth = len(label) - len(label.lstrip(" "))
        draw.text((60 + 30 * depth, y), label.strip(), fill=20)
        for x, value in zip((760, 960), values):
            if value:
                draw.text((x - 6 * len(value), y), value, fill=20)
        y += 36
    return image.rotate(0.4, fillcolor=250)


def jpeg(image: Image.Image, quality=75) -> bytes:
    out = io.BytesIO()
    image.save(out, "JPEG", quality=quality)
    return out.getvalue()


def main() -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    page = jpeg(render(BALANCE_ROWS))
    (FIXTURES / "scan_page.jpg").write_bytes(page)
    (FIXTURES / "scanned_balance_sheet.pdf").write_bytes(build_pdf([Page(image=page)]))
    (FIXTURES / "mixed_text_and_scan.pdf").write_bytes(build_pdf([Page(cells_for(PL_ROWS)), Page(image=page)]))
    blurred = render(BALANCE_ROWS).resize((300, 400)).filter(ImageFilter.GaussianBlur(2)).resize((1200, 1600))
    (FIXTURES / "low_quality_scan.pdf").write_bytes(build_pdf([Page(image=jpeg(blurred, quality=20))]))
    print("written to", FIXTURES)


if __name__ == "__main__":
    main()
