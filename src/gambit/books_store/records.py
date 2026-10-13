"""Database-neutral rows for one stored analysis, and the check run before a report is served.

:func:`records_from_analysis` turns an engine :class:`~gambit.books.report.Analysis` and its
canonical report JSON into plain records, refusing anything that cannot be stored exactly.
:func:`verify_report` proves that a canonical report and the stored rows describe the same
analysis: the SHA-256 must match, and every snapshot field, period, source line, metric (value,
exact fraction, status, evidence) and finding in the JSON must equal the stored rows. Every
repository implementation uses both, so SQLite and a future PostgreSQL store behave the same.

No SQL and no database driver here.
"""

from __future__ import annotations

import decimal
import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import NoReturn

from gambit.books.contracts import (
    REPORT_SCHEMA_VERSION,
    SUPPORTED_CURRENCIES,
    UNIT_SCALES,
    MetricStatus,
    Money,
    ResultStatus,
    SnapshotState,
    ValueKind,
)
from gambit.books.metrics import RATIO_PLACES, ratio
from gambit.books.report import Analysis, find_reference_problems
from gambit.books_store.repository import BooksIntegrityError, BooksStoreError, EvidenceLine

STORABLE_RESULTS = ("complete", "partial")
_EXACT = decimal.Context(prec=80)
_BLANK_STATES = ("blank", "unparseable")
_ZERO_STATES = ("explicit_zero", "owner_declared_zero")


@dataclass(frozen=True, slots=True)
class SnapshotRecord:
    snapshot_key: str
    content_hash: str
    schema_version: str
    parser_version: str
    validation_state: str
    currency: str
    unit_scale: int
    source_kind: str
    source_sha256: str
    record_count: int
    owner_confirmation: str
    unrecognized_columns: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PeriodRecord:
    period_id: str
    seq: int
    start_date: str
    end_date: str
    period_type: str
    accounting_basis: str
    status: str
    blocked_by: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class LineRecord:
    line_id: str
    period_id: str
    source_ref: str
    source_id: str | None
    account_label: str
    original_category_label: str
    category: str | None
    subcategory: str | None
    suggested_categories: tuple[str, ...]
    mapping_status: str
    line_role: str
    validation_status: str
    value_state: str
    amount_minor: int | None  # exact minor units; None = no value (never 0)
    currency: str


@dataclass(frozen=True, slots=True)
class MetricRecord:
    metric_id: str
    seq: int
    formula_id: str
    value_kind: str
    status: str
    unit: str
    period_id: str
    comparison_period_id: str | None
    subject: str | None
    value_minor: int | None
    ratio_numerator: int | None  # exact ratio = numerator / denominator (minor units)
    ratio_denominator: int | None
    ratio_rounded_micros: int | None  # rounded projection: 6 places half-even, times 10**6
    value_flag: bool | None
    reason: str | None
    missing: tuple[str, ...]
    inputs: tuple[str, ...]  # 'line:<id>', 'metric:<id>' or 'period:<id>', in engine order


@dataclass(frozen=True, slots=True)
class FindingRecord:
    finding_id: str
    seq: int
    classification: str
    status: str
    text: str
    limitations: tuple[str, ...]
    metric_ids: tuple[str, ...]
    evidence_refs: tuple[str, ...]  # 'line:<id>' or 'period:<id>'


@dataclass(frozen=True, slots=True)
class ReportRecord:
    schema_version: str
    business_label: str
    generated_at: str
    result_status: str
    report_json: str
    report_sha256: str


@dataclass(frozen=True, slots=True)
class AnalysisRecords:
    snapshot: SnapshotRecord
    periods: tuple[PeriodRecord, ...]
    lines: tuple[LineRecord, ...]
    metrics: tuple[MetricRecord, ...]
    findings: tuple[FindingRecord, ...]
    report: ReportRecord


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- analysis -> records


def _refuse(message: str) -> NoReturn:
    raise BooksStoreError(message)


def _check_refs(refs: tuple[str, ...], kinds: tuple[str, ...]) -> None:
    for ref in refs:
        kind, sep, value = ref.partition(":")
        if not sep or kind not in kinds or not value:
            _refuse("An evidence reference is not in a supported form.")


def _exact_minor(amount: object, currency: str) -> int:
    if not isinstance(amount, Money) or type(amount.minor) is not int:
        _refuse("Monetary values must be exact integer minor units.")
    if amount.currency != currency:
        _refuse("Monetary values must be in the snapshot currency.")
    return amount.minor


def _line_record(line, currency: str) -> LineRecord:
    minor = None if line.amount is None else _exact_minor(line.amount, currency)
    if minor is not None and line.currency != currency:
        _refuse("Monetary values must be in the snapshot currency.")
    state = str(line.value_state)
    if (minor is None) != (state in _BLANK_STATES):
        _refuse("A line amount does not match its value state.")
    if state in _ZERO_STATES and minor != 0:
        _refuse("An explicit zero must be stored as exactly zero.")
    if state == "present" and minor == 0:
        _refuse("A present amount of zero must be recorded as an explicit zero.")
    return LineRecord(
        line_id=line.line_id,
        period_id=line.period_id,
        source_ref=line.source_ref,
        source_id=line.source_id,
        account_label=line.account_label,
        original_category_label=line.original_category_label,
        category=str(line.category) if line.category is not None else None,
        subcategory=line.subcategory,
        suggested_categories=tuple(line.suggested_categories),
        mapping_status=str(line.mapping_status),
        line_role=str(line.line_role),
        validation_status=str(line.validation_status),
        value_state=state,
        amount_minor=minor,
        currency=line.currency,
    )


def _metric_record(seq: int, metric, currency: str) -> MetricRecord:
    kind, status, value, exact = metric.value_kind, metric.status, metric.value, metric.exact
    value_minor = numerator = denominator = micros = None
    flag: bool | None = None
    if kind is not ValueKind.RATIO and exact is not None:
        _refuse("Only ratios carry an exact fraction.")
    if kind is ValueKind.MONEY:
        if status is MetricStatus.OK:
            value_minor = _exact_minor(value, currency)
        elif value is not None:
            _refuse("A money metric without a result must not carry a value.")
    elif kind is ValueKind.RATIO:
        if status is MetricStatus.OK:
            if (
                not isinstance(value, Decimal)
                or not value.is_finite()
                or value.as_tuple().exponent != -RATIO_PLACES
            ):
                _refuse("A ratio must be a finite 6-place Decimal.")
            if (
                not isinstance(exact, tuple)
                or len(exact) != 2
                or any(type(part) is not int for part in exact)
                or exact[1] <= 0
            ):
                _refuse("A ratio must keep its exact fraction with a positive denominator.")
            if ratio(*exact) != value:
                _refuse("A ratio's rounded value does not match its exact fraction.")
            numerator, denominator = exact
            micros = int(value.scaleb(RATIO_PLACES, context=_EXACT))
        elif value is not None or exact is not None:
            _refuse("A ratio without a result must not carry a value.")
    else:
        if value is not None and not isinstance(value, bool):
            _refuse("A flag metric must be true, false or empty.")
        flag = value
    inputs = tuple(metric.inputs)
    _check_refs(inputs, ("line", "metric", "period"))
    return MetricRecord(
        metric_id=metric.metric_id,
        seq=seq,
        formula_id=metric.formula_id,
        value_kind=str(kind),
        status=str(status),
        unit=metric.unit,
        period_id=metric.period_id,
        comparison_period_id=metric.comparison_period_id,
        subject=metric.subject,
        value_minor=value_minor,
        ratio_numerator=numerator,
        ratio_denominator=denominator,
        ratio_rounded_micros=micros,
        value_flag=flag,
        reason=metric.reason,
        missing=tuple(metric.missing),
        inputs=inputs,
    )


def _report_record(report_json: str) -> ReportRecord:
    if not isinstance(report_json, str):
        _refuse("The canonical report must be JSON text.")
    try:
        data = json.loads(report_json)
        fields = (
            data["schema_version"], data["business_label"], data["generated_at"], data["result_status"]
        )
    except (ValueError, TypeError, KeyError):
        _refuse("The canonical report is not a valid report document.")
    if not all(isinstance(item, str) for item in fields):
        _refuse("The canonical report is not a valid report document.")
    return ReportRecord(*fields, report_json=report_json, report_sha256=sha256_text(report_json))


def records_from_analysis(analysis: Analysis, report_json: str) -> AnalysisRecords:
    """Records for a complete or partial analysis. Raises BooksStoreError for anything else."""
    snapshot = analysis.snapshot
    if (
        snapshot is None
        or analysis.result_status is ResultStatus.BLOCKED
        or snapshot.validation_state is SnapshotState.BLOCKED
    ):
        _refuse("Blocked analyses are not stored.")
    currency = snapshot.currency
    if currency not in SUPPORTED_CURRENCIES or snapshot.unit_scale not in UNIT_SCALES:
        _refuse("The analysis does not have one supported currency and unit scale.")
    provenance = snapshot.provenance
    if provenance.owner_confirmation != "not_confirmed":
        _refuse("Owner confirmation is not supported yet.")

    snapshot_record = SnapshotRecord(
        snapshot_key=snapshot.snapshot_id,
        content_hash=snapshot.content_hash,
        schema_version=snapshot.schema_version,
        parser_version=provenance.parser_version,
        validation_state=str(snapshot.validation_state),
        currency=currency,
        unit_scale=snapshot.unit_scale,
        source_kind=provenance.source_kind,
        source_sha256=provenance.source_sha256,
        record_count=provenance.record_count,
        owner_confirmation=provenance.owner_confirmation,
        unrecognized_columns=tuple(provenance.unrecognized_columns),
    )
    ordered = sorted(snapshot.periods, key=lambda p: (p.start_date, p.end_date))
    periods = tuple(
        PeriodRecord(
            period_id=period.period_id,
            seq=seq,
            start_date=period.start_date.isoformat(),
            end_date=period.end_date.isoformat(),
            period_type=str(period.period_type),
            accounting_basis=str(period.accounting_basis),
            status="blocked" if period.period_id in analysis.blocked else "analyzed",
            blocked_by=tuple(analysis.blocked.get(period.period_id, ())),
        )
        for seq, period in enumerate(ordered)
    )
    lines = tuple(_line_record(line, currency) for line in snapshot.lines)
    metrics = tuple(_metric_record(seq, metric, currency) for seq, metric in enumerate(analysis.metrics))
    findings = []
    for seq, finding in enumerate(analysis.findings):
        evidence = tuple(finding.evidence_refs)
        _check_refs(evidence, ("line", "period"))
        findings.append(FindingRecord(
            finding_id=finding.finding_id,
            seq=seq,
            classification=str(finding.classification),
            status=str(finding.status),
            text=finding.text,
            limitations=tuple(finding.limitations),
            metric_ids=tuple(finding.metric_ids),
            evidence_refs=evidence,
        ))
    report = _report_record(report_json)
    if report.result_status != str(analysis.result_status):
        _refuse("The canonical report does not belong to this analysis.")
    records = AnalysisRecords(snapshot_record, periods, lines, metrics, tuple(findings), report)
    try:
        verify_report(records)
    except BooksIntegrityError:
        _refuse("The canonical report does not match the analysis it was built from.")
    return records


# --------------------------------------------------------------------------- verification


def _mismatch(what: str) -> NoReturn:
    raise BooksIntegrityError(f"The stored report failed its integrity check ({what}).")


def _money_text(minor: int | None, currency: str) -> str | None:
    return None if minor is None else Money(minor, currency).format()


def _metric_value(record: MetricRecord, currency: str) -> object:
    if record.value_kind == "money":
        return _money_text(record.value_minor, currency)
    if record.value_kind == "ratio":
        if record.ratio_numerator is None:
            return None
        rounded = Decimal(record.ratio_rounded_micros).scaleb(-RATIO_PLACES, context=_EXACT)
        if ratio(record.ratio_numerator, record.ratio_denominator) != rounded:
            _mismatch(f"rounded ratio {record.metric_id}")
        return format(rounded, "f")
    return record.value_flag


def _compare(report: dict, records: AnalysisRecords) -> None:
    stored = records.report
    snap = records.snapshot
    if report["schema_version"] != REPORT_SCHEMA_VERSION or stored.schema_version != REPORT_SCHEMA_VERSION:
        _mismatch("unsupported report schema")
    for key in ("business_label", "generated_at", "result_status"):
        if report[key] != getattr(stored, key):
            _mismatch(key)
    if stored.result_status not in STORABLE_RESULTS:
        _mismatch("result status")

    if report["snapshot"] != {
        "snapshot_id": snap.snapshot_key,
        "content_hash": snap.content_hash,
        "schema_version": snap.schema_version,
        "validation_state": snap.validation_state,
        "currency": snap.currency,
        "unit_scale": snap.unit_scale,
    }:
        _mismatch("snapshot")
    provenance = report["provenance_summary"]
    if provenance["source"] != {
        "kind": snap.source_kind,
        "sha256": snap.source_sha256,
        "record_count": snap.record_count,
        "parser_version": snap.parser_version,
        "owner_confirmation": snap.owner_confirmation,
    }:
        _mismatch("source provenance")

    periods = [
        (p["period_id"], p["start_date"], p["end_date"], p["period_type"], p["accounting_basis"],
         p["status"], tuple(p["blocked_by"]))
        for p in report["reporting_periods"]
    ]
    if periods != [
        (p.period_id, p.start_date, p.end_date, p.period_type, p.accounting_basis, p.status, p.blocked_by)
        for p in records.periods
    ]:
        _mismatch("reporting periods")

    expected_lines = {
        line.line_id: {
            "source_ref": line.source_ref,
            "period_id": line.period_id,
            "account": line.account_label,
            "subcategory": line.subcategory,
            "original_category": line.original_category_label,
            "category": line.category,
            "suggested_categories": list(line.suggested_categories),
            "mapping_status": line.mapping_status,
            "line_role": line.line_role,
            "value_state": line.value_state,
            "validation_status": line.validation_status,
            "amount": _money_text(line.amount_minor, line.currency),
            "currency": line.currency or None,
        }
        for line in records.lines
    }
    if provenance["lines"] != expected_lines:
        _mismatch("source lines")

    metrics = report["metrics"]
    if len(metrics) != len(records.metrics):
        _mismatch("metric count")
    for got, record in zip(metrics, records.metrics):
        expected = {
            "id": record.metric_id,
            "formula_id": record.formula_id,
            "period_id": record.period_id,
            "comparison_period_id": record.comparison_period_id,
            "subject": record.subject,
            "value_kind": record.value_kind,
            "value": _metric_value(record, snap.currency),
            "value_exact": (
                f"{record.ratio_numerator}/{record.ratio_denominator}"
                if record.ratio_numerator is not None else None
            ),
            "unit": record.unit,
            "status": record.status,
            "evidence_refs": list(record.inputs),
            "reason": record.reason,
            "missing": list(record.missing),
        }
        if {key: value for key, value in got.items() if key != "label"} != expected:
            _mismatch(f"metric {record.metric_id}")

    if report["findings"] != [
        {
            "id": f.finding_id,
            "classification": f.classification,
            "status": f.status,
            "text": f.text,
            "metric_ids": list(f.metric_ids),
            "evidence_refs": list(f.evidence_refs),
            "limitations": list(f.limitations),
        }
        for f in records.findings
    ]:
        _mismatch("findings")

    if find_reference_problems(report):
        _mismatch("evidence references")


def verify_report(records: AnalysisRecords) -> dict:
    """Return the parsed canonical report, or raise BooksIntegrityError. Never partially passes."""
    stored = records.report
    if sha256_text(stored.report_json) != stored.report_sha256:
        _mismatch("hash")
    try:
        report = json.loads(stored.report_json)
    except ValueError:
        _mismatch("not JSON")
    if not isinstance(report, dict):
        _mismatch("not a report document")
    try:
        _compare(report, records)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, decimal.DecimalException):
        _mismatch("malformed report")
    return report


# --------------------------------------------------------------------------- evidence


def trace_metric_lines(records: AnalysisRecords, metric_id: str) -> tuple[LineRecord, ...] | None:
    """Every source line a metric depends on, in file order. None when the metric is unknown."""
    by_id = {metric.metric_id: metric for metric in records.metrics}
    if metric_id not in by_id:
        return None
    seen: set[str] = set()
    wanted: set[str] = set()
    stack = [metric_id]
    while stack:
        current = stack.pop()
        if current in seen or current not in by_id:
            continue
        seen.add(current)
        for ref in by_id[current].inputs:
            kind, _, value = ref.partition(":")
            if kind == "line":
                wanted.add(value)
            elif kind == "metric":
                stack.append(value)
    return tuple(line for line in records.lines if line.line_id in wanted)


def evidence_lines(records: AnalysisRecords, metric_id: str) -> tuple[EvidenceLine, ...] | None:
    lines = trace_metric_lines(records, metric_id)
    if lines is None:
        return None
    return tuple(
        EvidenceLine(
            line_id=line.line_id,
            source_ref=line.source_ref,
            period_id=line.period_id,
            account_label=line.account_label,
            category=line.category,
            subcategory=line.subcategory,
            line_role=line.line_role,
            value_state=line.value_state,
            amount=None if line.amount_minor is None else Money(line.amount_minor, line.currency),
        )
        for line in lines
    )
