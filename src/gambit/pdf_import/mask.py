"""Remove contact details from extracted text before it is shown or sent anywhere. Amounts are never touched: a pattern
that could eat a figure is not used."""

from __future__ import annotations

import re

from gambit.pdf_import.extract import PdfText

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(
    r"(?<![\w.,])(?:\+\d{1,3}[ .-]?)?(?:\(\d{2,4}\)[ .-]?\d{3,4}[ .-]?\d{3,4}|\d{3}[-.]\d{3}[-.]\d{4}"
    r"|\+\d{1,3}[ .-]\d{2,4}[ .-]\d{3,4}[ .-]\d{3,4})(?![\w])")
_STREET = re.compile(
    r"\b\d{1,5}\s+[A-Z][\w'.-]*(?:\s+[A-Z][\w'.-]*)*\s+"
    r"(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Drive|Dr|Way|Close|Court|Boulevard|Blvd)\b\.?")
_CARD = re.compile(r"(?<![\d.,])\d{4}(?:[ -]\d{4}){3,4}(?![\d.,])")  # four-digit groups: a card number, never an amount


def mask_line(line: str) -> str:
    line = _EMAIL.sub("[email]", line)
    line = _CARD.sub("[card]", line)
    line = _PHONE.sub("[phone]", line)
    return _STREET.sub("[address]", line)


def mask(text: PdfText) -> PdfText:
    return PdfText(tuple(tuple(mask_line(line) for line in lines) for lines in text.pages))
