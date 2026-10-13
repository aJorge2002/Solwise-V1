"""Validation and safe normalisation of incoming business records.

These are pure functions: nothing here touches the database. A value that cannot be
read safely is rejected, never repaired or guessed. Normalised forms are used only to
compare values. Text is stored as received, so the original display name is preserved.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Any

COMPARED_FIELDS = ("name", "primary_domain", "industry", "location")
_STRING_FIELDS = (*COMPARED_FIELDS, "external_id", "source_url")
_SCHEME = re.compile(r"^https?://")
_HOSTNAME = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")


class DocumentError(Exception):
    """The whole document is unusable, so nothing is imported."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class RecordError:
    """One record is invalid. Other records are unaffected."""

    code: str
    field: str | None
    message: str


@dataclass(frozen=True)
class Header:
    """Document-level values that apply to every record."""

    provider: str | None
    retrieved_at: str | None
    records: list[Any]


@dataclass(frozen=True)
class Candidate:
    """A record that passed validation, ready to compare with the database."""

    raw: dict[str, Any]  # exactly as received
    provider: str | None
    external_id: str | None
    source_url: str | None
    retrieved_at: str | None
    values: dict[str, str | None]  # what would be stored in businesses
    original: dict[str, str | None]  # incoming text as received, shown to reviewers
    keys: dict[str, str | None]  # normalised forms, used only for comparison
    record_hash: str


def text_key(value: str) -> str | None:
    """Comparison form of free text: Unicode NFC, case-folded, whitespace collapsed."""
    key = " ".join(unicodedata.normalize("NFC", value).casefold().split())
    return key or None


def domain_key(value: str) -> str | None:
    """Comparison and storage form of a domain: lower case, no scheme, no trailing slash.

    Raises ValueError when what remains is not a bare domain name. Nothing is guessed:
    a path, port or space makes the value invalid rather than being cut off.
    """
    key = _SCHEME.sub("", value.strip().casefold()).rstrip("/")
    if not key:
        return None
    if not _HOSTNAME.match(key):
        raise ValueError("not a bare domain name")
    return key


def comparison_key(column: str, value: str | None) -> str | None:
    """Comparison form of an already stored value. Never raises."""
    if value is None:
        return None
    if column == "primary_domain":
        try:
            return domain_key(value)
        except ValueError:
            pass
    return text_key(value)


def _text_or_none(value: str | None) -> str | None:
    return value if value is not None and value.strip() else None


def parse_document(document: Any) -> Header:
    """Check the top-level structure. Raises DocumentError if the document is unusable."""
    if not isinstance(document, dict):
        raise DocumentError("invalid_structure", "The top level must be a JSON object.")
    records = document.get("businesses")
    if not isinstance(records, list):
        raise DocumentError("invalid_structure", "'businesses' must be a list.")

    provider = document.get("provider")
    if provider is not None:
        if not isinstance(provider, str) or not provider.strip():
            raise DocumentError(
                "invalid_structure", "'provider' must be a non-empty string when present."
            )
        provider = provider.strip()

    retrieved_at = document.get("retrieved_at")
    if retrieved_at is not None:
        try:
            datetime.fromisoformat(retrieved_at)
        except (TypeError, ValueError):
            raise DocumentError(
                "invalid_structure", "'retrieved_at' must be an ISO-8601 timestamp when present."
            ) from None
    return Header(provider, retrieved_at, records)


def validate_record(raw: Any, header: Header) -> Candidate | RecordError:
    """Check one record. Only 'name' is required; every other field is optional."""
    if not isinstance(raw, dict):
        return RecordError("record_not_object", None, "Each record must be a JSON object.")
    for column in _STRING_FIELDS:
        value = raw.get(column)
        if value is not None and not isinstance(value, str):
            return RecordError("invalid_type", column, f"'{column}' must be a string.")
    if not (raw.get("name") or "").strip():
        return RecordError(
            "missing_required_field", "name", "'name' is required and cannot be blank."
        )

    external_id = _text_or_none(raw.get("external_id"))
    if external_id is not None:
        external_id = external_id.strip()
        if header.provider is None:
            return RecordError(
                "external_id_requires_provider",
                "external_id",
                "'external_id' needs a top-level 'provider' to give it a scope.",
            )
    try:
        domain = domain_key(raw.get("primary_domain") or "")
    except ValueError:
        return RecordError(
            "invalid_value",
            "primary_domain",
            "'primary_domain' must be a bare domain such as example.com.",
        )

    values = {
        "name": raw["name"],
        "primary_domain": domain,
        "industry": _text_or_none(raw.get("industry")),
        "location": _text_or_none(raw.get("location")),
    }
    original = {**values, "primary_domain": _text_or_none(raw.get("primary_domain"))}
    keys = {column: comparison_key(column, values[column]) for column in COMPARED_FIELDS}

    # The hash covers identity plus normalised content, not provenance such as retrieved_at,
    # so the same business data seen again later is recognised as a duplicate.
    fingerprint = json.dumps(
        {"provider": header.provider, "external_id": external_id, **keys},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return Candidate(
        raw=raw,
        provider=header.provider,
        external_id=external_id,
        source_url=_text_or_none(raw.get("source_url")),
        retrieved_at=header.retrieved_at,
        values=values,
        original=original,
        keys=keys,
        record_hash=hashlib.sha256(fingerprint.encode("utf-8")).hexdigest(),
    )
