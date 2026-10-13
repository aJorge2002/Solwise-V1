-- Gambit books.db, schema version 2. A separate SQLite file from gambit.db (never mixed).
--
-- v2 = v1 plus ONE nullable column, workspaces.business_ref, a unique index on (owner_id, business_ref) and a
-- trigger that makes the link permanent. Everything else is exactly schema_v1.sql, which stays unchanged: it is
-- the contract an existing v1 file is upgraded from (sqlite_repository._V1_TO_V2_STEPS). A fresh file is created
-- from this file; a v1 file is upgraded in place, in one transaction. Both end with an identical structure
-- (tests/test_books_migration_v2.py proves it).
--
-- business_ref is the id of a saved business in gambit.db (a different file, so it cannot be a foreign key; the
-- web layer checks that the business exists). NULL = a standalone workspace, as every v1 workspace is. An owner
-- has at most one workspace per business. Deleting the workspace deletes its link with it.
--
-- Rules every table follows
--   * STRICT typing: a REAL can never be stored in an INTEGER money column.
--   * owner_id on every row, and composite foreign keys (parent_id, owner_id), so a row can never
--     attach to another owner's workspace or snapshot. Workspaces are the ownership root.
--   * Money is INTEGER minor units (cents for USD). NULL means "no value" and is never 0; the
--     CHECK constraints keep a blank or unreadable amount NULL and an explicit zero exactly 0.
--   * Ratios keep their full precision as an exact fraction (ratio_numerator / ratio_denominator,
--     both in minor units). ratio_rounded_micros is a ROUNDED PROJECTION: the fraction rounded to
--     6 decimal places (half-even) times 1,000,000, identical to the report's "value". It exists
--     for display and sorting only; the exact fraction is the authoritative value.
--   * Rows are written once. UPDATE is blocked by triggers. Deletion happens only by cascade from
--     a snapshot (one report) or a workspace, in one transaction. Evidence that a metric or a
--     finding depends on cannot be deleted on its own (foreign keys with NO ACTION).
--   * No foreign key uses SET NULL or SET DEFAULT (those would be UPDATEs). A future
--     source_artifacts table for original uploads will reference snapshots, never the reverse,
--     so original-only deletion can remove an original without touching the immutable analysis,
--     and original-plus-derived deletion removes both.
--   * Original uploads are not stored in v1 at all. owner_confirmation stays 'not_confirmed'
--     until a real confirmation workflow exists (that will be a v2 migration).
--
-- All SQL that reads or writes this file lives in gambit/books_store/sqlite_repository.py.

CREATE TABLE workspaces (
    id         TEXT NOT NULL PRIMARY KEY CHECK (length(id) = 32 AND id NOT GLOB '*[^0-9a-f]*'),
    owner_id   TEXT NOT NULL CHECK (length(owner_id) BETWEEN 1 AND 128),
    name       TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    created_at TEXT NOT NULL,
    business_ref TEXT CHECK (business_ref IS NULL OR (length(business_ref) BETWEEN 1 AND 64 AND business_ref NOT GLOB '*[^A-Za-z0-9_-]*')),
    UNIQUE (id, owner_id)
) STRICT;
CREATE INDEX ix_workspaces_owner ON workspaces (owner_id, created_at);
CREATE UNIQUE INDEX ux_workspaces_business ON workspaces (owner_id, business_ref) WHERE business_ref IS NOT NULL;

CREATE TABLE snapshots (
    id                   TEXT NOT NULL PRIMARY KEY CHECK (length(id) = 32 AND id NOT GLOB '*[^0-9a-f]*'),
    owner_id             TEXT NOT NULL,
    workspace_id         TEXT NOT NULL,
    snapshot_key         TEXT NOT NULL,
    content_hash         TEXT NOT NULL CHECK (length(content_hash) = 64 AND content_hash NOT GLOB '*[^0-9a-f]*'),
    schema_version       TEXT NOT NULL,
    parser_version       TEXT NOT NULL,
    validation_state     TEXT NOT NULL CHECK (validation_state IN ('validated', 'partial')),
    currency             TEXT NOT NULL CHECK (currency GLOB '[A-Z][A-Z][A-Z]'),
    unit_scale           INTEGER NOT NULL CHECK (unit_scale IN (1, 1000, 1000000)),
    source_kind          TEXT NOT NULL CHECK (source_kind = 'csv'),
    source_sha256        TEXT NOT NULL CHECK (length(source_sha256) = 64 AND source_sha256 NOT GLOB '*[^0-9a-f]*'),
    record_count         INTEGER NOT NULL CHECK (record_count > 0),
    owner_confirmation   TEXT NOT NULL CHECK (owner_confirmation = 'not_confirmed'),
    unrecognized_columns TEXT NOT NULL,
    created_at           TEXT NOT NULL,
    UNIQUE (id, owner_id),
    UNIQUE (workspace_id, content_hash),
    FOREIGN KEY (workspace_id, owner_id) REFERENCES workspaces (id, owner_id) ON DELETE CASCADE
) STRICT;
CREATE INDEX ix_snapshots_owner ON snapshots (owner_id, workspace_id, created_at);

CREATE TABLE snapshot_periods (
    snapshot_id      TEXT NOT NULL,
    owner_id         TEXT NOT NULL,
    period_id        TEXT NOT NULL,
    seq              INTEGER NOT NULL CHECK (seq >= 0),
    start_date       TEXT NOT NULL CHECK (start_date GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9]'),
    end_date         TEXT NOT NULL CHECK (end_date GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9]'),
    period_type      TEXT NOT NULL CHECK (period_type IN ('month', 'quarter', 'year', 'other')),
    accounting_basis TEXT NOT NULL CHECK (accounting_basis IN ('cash', 'accrual', 'unknown')),
    status           TEXT NOT NULL CHECK (status IN ('analyzed', 'blocked')),
    blocked_by       TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, period_id),
    UNIQUE (snapshot_id, seq),
    CHECK (end_date >= start_date),
    CHECK ((status = 'blocked') = (blocked_by <> '[]')),
    FOREIGN KEY (snapshot_id, owner_id) REFERENCES snapshots (id, owner_id) ON DELETE CASCADE
) STRICT;

CREATE TABLE snapshot_lines (
    snapshot_id             TEXT NOT NULL,
    owner_id                TEXT NOT NULL,
    line_id                 TEXT NOT NULL CHECK (line_id GLOB 'L[0-9][0-9][0-9][0-9][0-9]*' AND substr(line_id, 2) NOT GLOB '*[^0-9]*'),
    period_id               TEXT NOT NULL,
    source_ref              TEXT NOT NULL,
    source_id               TEXT,
    account_label           TEXT NOT NULL,
    original_category_label TEXT NOT NULL,
    category                TEXT CHECK (category IN ('revenue', 'revenue_adjustment', 'cogs', 'opex',
                                'other_income', 'other_expense', 'tax',
                                'net_revenue', 'gross_profit', 'operating_profit', 'net_profit')),
    subcategory             TEXT,
    suggested_categories    TEXT NOT NULL,
    mapping_status          TEXT NOT NULL CHECK (mapping_status IN ('mapped', 'suggested', 'unmapped')),
    line_role               TEXT NOT NULL CHECK (line_role IN ('detail', 'stated_subtotal', 'stated_total')),
    validation_status       TEXT NOT NULL CHECK (validation_status IN ('valid', 'warning', 'blocked')),
    value_state             TEXT NOT NULL CHECK (value_state IN ('present', 'blank', 'explicit_zero',
                                'owner_declared_zero', 'unparseable')),
    amount_minor            INTEGER,
    currency                TEXT NOT NULL CHECK (currency = '' OR currency GLOB '[A-Z][A-Z][A-Z]'),
    PRIMARY KEY (snapshot_id, line_id),
    CHECK ((amount_minor IS NULL) = (value_state IN ('blank', 'unparseable'))),
    CHECK (value_state NOT IN ('explicit_zero', 'owner_declared_zero') OR amount_minor = 0),
    CHECK (value_state <> 'present' OR amount_minor <> 0),
    CHECK (amount_minor IS NULL OR currency <> ''),
    CHECK ((category IS NULL) = (mapping_status <> 'mapped')),
    FOREIGN KEY (snapshot_id, owner_id) REFERENCES snapshots (id, owner_id) ON DELETE CASCADE,
    FOREIGN KEY (snapshot_id, period_id) REFERENCES snapshot_periods (snapshot_id, period_id) ON DELETE CASCADE
) STRICT;
CREATE INDEX ix_lines_period ON snapshot_lines (snapshot_id, period_id);

CREATE TABLE metrics (
    snapshot_id          TEXT NOT NULL,
    owner_id             TEXT NOT NULL,
    metric_id            TEXT NOT NULL,
    seq                  INTEGER NOT NULL CHECK (seq >= 0),
    formula_id           TEXT NOT NULL,
    value_kind           TEXT NOT NULL CHECK (value_kind IN ('money', 'ratio', 'flag')),
    status               TEXT NOT NULL CHECK (status IN ('ok', 'missing', 'invalid', 'blocked', 'not_comparable', 'failed')),
    unit                 TEXT NOT NULL,
    period_id            TEXT NOT NULL,
    comparison_period_id TEXT,
    subject              TEXT,
    value_minor          INTEGER,
    ratio_numerator      INTEGER,
    ratio_denominator    INTEGER CHECK (ratio_denominator > 0),
    ratio_rounded_micros INTEGER,
    value_flag           INTEGER CHECK (value_flag IN (0, 1)),
    reason               TEXT,
    missing              TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, metric_id),
    UNIQUE (snapshot_id, seq),
    CHECK ((value_minor IS NOT NULL) = (value_kind = 'money' AND status = 'ok')),
    CHECK ((ratio_numerator IS NOT NULL) = (value_kind = 'ratio' AND status = 'ok')),
    CHECK ((ratio_denominator IS NOT NULL) = (ratio_numerator IS NOT NULL)),
    CHECK ((ratio_rounded_micros IS NOT NULL) = (ratio_numerator IS NOT NULL)),
    CHECK (value_flag IS NULL OR value_kind = 'flag'),
    CHECK (value_kind <> 'flag' OR status <> 'ok' OR value_flag = 1),
    CHECK (status = 'ok' OR reason IS NOT NULL),
    FOREIGN KEY (snapshot_id, owner_id) REFERENCES snapshots (id, owner_id) ON DELETE CASCADE,
    FOREIGN KEY (snapshot_id, period_id) REFERENCES snapshot_periods (snapshot_id, period_id),
    FOREIGN KEY (snapshot_id, comparison_period_id) REFERENCES snapshot_periods (snapshot_id, period_id)
) STRICT;

CREATE TABLE metric_inputs (
    snapshot_id     TEXT NOT NULL,
    owner_id        TEXT NOT NULL,
    metric_id       TEXT NOT NULL,
    seq             INTEGER NOT NULL CHECK (seq >= 0),
    line_id         TEXT,
    input_metric_id TEXT,
    period_id       TEXT,
    PRIMARY KEY (snapshot_id, metric_id, seq),
    CHECK ((line_id IS NOT NULL) + (input_metric_id IS NOT NULL) + (period_id IS NOT NULL) = 1),
    FOREIGN KEY (snapshot_id, owner_id) REFERENCES snapshots (id, owner_id) ON DELETE CASCADE,
    FOREIGN KEY (snapshot_id, metric_id) REFERENCES metrics (snapshot_id, metric_id) ON DELETE CASCADE,
    FOREIGN KEY (snapshot_id, line_id) REFERENCES snapshot_lines (snapshot_id, line_id),
    FOREIGN KEY (snapshot_id, input_metric_id) REFERENCES metrics (snapshot_id, metric_id),
    FOREIGN KEY (snapshot_id, period_id) REFERENCES snapshot_periods (snapshot_id, period_id)
) STRICT;
CREATE INDEX ix_metric_inputs_line ON metric_inputs (snapshot_id, line_id);
CREATE INDEX ix_metric_inputs_metric ON metric_inputs (snapshot_id, input_metric_id);

CREATE TABLE findings (
    snapshot_id    TEXT NOT NULL,
    owner_id       TEXT NOT NULL,
    finding_id     TEXT NOT NULL CHECK (finding_id GLOB 'F[0-9][0-9][0-9]*'),
    seq            INTEGER NOT NULL CHECK (seq >= 0),
    classification TEXT NOT NULL CHECK (classification IN ('VERIFIED_FACT', 'CALCULATION', 'HYPOTHESIS', 'MISSING_INFORMATION')),
    status         TEXT NOT NULL CHECK (status IN ('verified', 'unverified', 'incomplete')),
    text           TEXT NOT NULL,
    limitations    TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, finding_id),
    UNIQUE (snapshot_id, seq),
    CHECK ((classification = 'HYPOTHESIS') = (status = 'unverified')),
    CHECK (classification <> 'MISSING_INFORMATION' OR status = 'incomplete'),
    FOREIGN KEY (snapshot_id, owner_id) REFERENCES snapshots (id, owner_id) ON DELETE CASCADE
) STRICT;

CREATE TABLE finding_refs (
    snapshot_id TEXT NOT NULL,
    owner_id    TEXT NOT NULL,
    finding_id  TEXT NOT NULL,
    role        TEXT NOT NULL CHECK (role IN ('metric', 'evidence')),
    seq         INTEGER NOT NULL CHECK (seq >= 0),
    metric_id   TEXT,
    line_id     TEXT,
    period_id   TEXT,
    PRIMARY KEY (snapshot_id, finding_id, role, seq),
    CHECK ((metric_id IS NOT NULL) + (line_id IS NOT NULL) + (period_id IS NOT NULL) = 1),
    CHECK ((role = 'metric') = (metric_id IS NOT NULL)),
    FOREIGN KEY (snapshot_id, owner_id) REFERENCES snapshots (id, owner_id) ON DELETE CASCADE,
    FOREIGN KEY (snapshot_id, finding_id) REFERENCES findings (snapshot_id, finding_id) ON DELETE CASCADE,
    FOREIGN KEY (snapshot_id, metric_id) REFERENCES metrics (snapshot_id, metric_id),
    FOREIGN KEY (snapshot_id, line_id) REFERENCES snapshot_lines (snapshot_id, line_id),
    FOREIGN KEY (snapshot_id, period_id) REFERENCES snapshot_periods (snapshot_id, period_id)
) STRICT;
CREATE INDEX ix_finding_refs_metric ON finding_refs (snapshot_id, metric_id);
CREATE INDEX ix_finding_refs_line ON finding_refs (snapshot_id, line_id);

CREATE TABLE reports (
    id             TEXT NOT NULL PRIMARY KEY CHECK (length(id) = 32 AND id NOT GLOB '*[^0-9a-f]*'),
    owner_id       TEXT NOT NULL,
    snapshot_id    TEXT NOT NULL UNIQUE,
    schema_version TEXT NOT NULL,
    business_label TEXT NOT NULL,
    generated_at   TEXT NOT NULL,
    result_status  TEXT NOT NULL CHECK (result_status IN ('complete', 'partial')),
    report_json    TEXT NOT NULL,
    report_sha256  TEXT NOT NULL CHECK (length(report_sha256) = 64 AND report_sha256 NOT GLOB '*[^0-9a-f]*'),
    created_at     TEXT NOT NULL,
    FOREIGN KEY (snapshot_id, owner_id) REFERENCES snapshots (id, owner_id) ON DELETE CASCADE
) STRICT;
CREATE INDEX ix_reports_owner ON reports (owner_id, created_at);

CREATE TRIGGER workspaces_identity_fixed BEFORE UPDATE OF id, owner_id ON workspaces
BEGIN SELECT RAISE(ABORT, 'workspace id and owner are immutable'); END;
CREATE TRIGGER workspaces_business_fixed BEFORE UPDATE OF business_ref ON workspaces
BEGIN SELECT RAISE(ABORT, 'a workspace business link is immutable'); END;
CREATE TRIGGER snapshots_immutable BEFORE UPDATE ON snapshots
BEGIN SELECT RAISE(ABORT, 'snapshots are immutable'); END;
CREATE TRIGGER snapshot_periods_immutable BEFORE UPDATE ON snapshot_periods
BEGIN SELECT RAISE(ABORT, 'snapshot periods are immutable'); END;
CREATE TRIGGER snapshot_lines_immutable BEFORE UPDATE ON snapshot_lines
BEGIN SELECT RAISE(ABORT, 'snapshot lines are immutable'); END;
CREATE TRIGGER metrics_immutable BEFORE UPDATE ON metrics
BEGIN SELECT RAISE(ABORT, 'metrics are immutable'); END;
CREATE TRIGGER metric_inputs_immutable BEFORE UPDATE ON metric_inputs
BEGIN SELECT RAISE(ABORT, 'metric inputs are immutable'); END;
CREATE TRIGGER findings_immutable BEFORE UPDATE ON findings
BEGIN SELECT RAISE(ABORT, 'findings are immutable'); END;
CREATE TRIGGER finding_refs_immutable BEFORE UPDATE ON finding_refs
BEGIN SELECT RAISE(ABORT, 'finding references are immutable'); END;
CREATE TRIGGER reports_immutable BEFORE UPDATE ON reports
BEGIN SELECT RAISE(ABORT, 'reports are immutable'); END;

PRAGMA user_version = 2;
