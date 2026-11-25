"""Page-level OCR for scanned PDF pages (2026-10-19). Optional and bounded.

The engine is the Tesseract command-line program, used only when it is installed on the server (``GAMBIT_TESSERACT_CMD`` names it,
else ``tesseract`` on PATH) and OCR is not switched off (``GAMBIT_OCR=off``). The page image is piped to it on stdin and its word list
(TSV: text, confidence, bounding box) is read from stdout: nothing is written to disk, nothing goes over the network. Each call has a
timeout; the caller caps how many pages are read. Without an engine, scanned pages are reported as not read: never guessed.

Images come out of the PDF through pypdf. A JPEG (DCTDecode) image is passed on as it is; other image encodings need Pillow, which pypdf
uses to convert them; without Pillow those pages are reported as not read."""

from __future__ import annotations

import csv
import io
import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Protocol

PAGE_TIMEOUT_SECONDS = 20
MAX_OCR_PAGES = 10
TOTAL_SECONDS = 90
LOW_CONFIDENCE = 80          # a figure read below this confidence is listed for the owner and stops automatic saving
MIN_IMAGE_BYTES = 2_000


@dataclass(frozen=True, slots=True)
class Word:
    text: str
    left: int
    top: int
    width: int
    height: int
    confidence: float          # 0-100
    line_key: tuple[int, int, int]   # (block, paragraph, line) from the engine


class OcrUnavailable(Exception):
    """No OCR engine on this server, or the page image cannot be handed to one. ``reason`` is plain words."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class OcrEngine(Protocol):
    name: str

    def words(self, image: bytes, timeout: float) -> list[Word]: ...


def parse_tsv(text: str) -> list[Word]:
    """Tesseract's TSV output -> words (level 5 rows with text)."""
    out: list[Word] = []
    reader = csv.DictReader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE)
    for row in reader:
        try:
            if row.get("level") != "5" or not (row.get("text") or "").strip():
                continue
            out.append(Word(row["text"].strip(), int(row["left"]), int(row["top"]), int(row["width"]), int(row["height"]),
                            float(row["conf"]), (int(row["block_num"]), int(row["par_num"]), int(row["line_num"]))))
        except (KeyError, TypeError, ValueError):
            continue
    return out


class TesseractEngine:
    name = "tesseract"

    def __init__(self, command: str) -> None:
        self.command = command

    def words(self, image: bytes, timeout: float) -> list[Word]:
        try:
            done = subprocess.run([self.command, "stdin", "stdout", "--psm", "6", "tsv"], input=image, capture_output=True,
                                  timeout=timeout, check=False)
        except subprocess.TimeoutExpired:
            raise OcrUnavailable("reading the scan took too long") from None
        except OSError:
            raise OcrUnavailable("the OCR program could not be started") from None
        if done.returncode != 0:
            raise OcrUnavailable("the OCR program could not read this page")
        return parse_tsv(done.stdout.decode("utf-8", errors="replace"))


def engine_from(environ: dict[str, str] | None = None) -> OcrEngine | None:
    """The configured engine, or None. Never raises."""
    env = os.environ if environ is None else environ
    if (env.get("GAMBIT_OCR") or "").strip().casefold() in ("off", "0", "false", "no"):
        return None
    command = (env.get("GAMBIT_TESSERACT_CMD") or "").strip() or shutil.which("tesseract")
    if not command or not (os.path.isfile(command) or shutil.which(command)):
        return None
    return TesseractEngine(command)


def _jpeg_streams(page) -> list[bytes]:
    """JPEG (DCTDecode) images drawn on the page, exactly as stored: no decoding library is needed for these."""
    found: list[bytes] = []
    try:
        xobjects = page["/Resources"].get_object().get("/XObject")
        items = xobjects.get_object().items() if xobjects is not None else []
        for _name, ref in items:
            obj = ref.get_object()
            if obj.get("/Subtype") != "/Image":
                continue
            filters = obj.get("/Filter")
            names = [str(f) for f in (filters if isinstance(filters, list) else [filters])] if filters is not None else []
            if names == ["/DCTDecode"]:
                found.append(bytes(obj._data))
    except Exception:
        return []
    return found


def page_image(page) -> bytes:
    """The largest image on a pypdf page, as bytes an OCR engine reads: a JPEG as stored; any other encoding converted by pypdf,
    which needs Pillow. Raises OcrUnavailable with the reason in plain words."""
    candidates = [d for d in _jpeg_streams(page) if len(d) >= MIN_IMAGE_BYTES]
    if not candidates:
        try:
            candidates = [image.data for image in page.images]
        except ImportError:
            raise OcrUnavailable("the scanned image on this page is stored in a format that needs the Pillow library, which is not "
                                 "installed on this server") from None
        except Exception:   # pypdf's own errors for a damaged image
            raise OcrUnavailable("the scanned image on this page could not be taken out of the PDF") from None
        candidates = [d for d in candidates if d and len(d) >= MIN_IMAGE_BYTES]
    if not candidates:
        raise OcrUnavailable("this page has no scanned image to read")
    return max(candidates, key=len)
