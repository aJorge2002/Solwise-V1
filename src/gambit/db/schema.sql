-- Gambit database schema, version 3 (Milestone 1 foundation, Milestone 2 ingestion tables,
-- Milestone 3 content hash on sources).
--
-- Upgrading from version 1 or 2: there is no automatic migration. init_db() refuses an older
-- database with SchemaVersionError and leaves the file unchanged. Create a new database
-- instead. Migrations are deferred until real data needs to be carried forward.
--
-- Conventions
--   * Primary keys are TEXT ids supplied by the code that inserts the row.
--     The id generator (ULID or UUID) is chosen later.
--   * Timestamps are TEXT in ISO-8601 UTC, for example 2026-10-08T20:01:32Z.
--   * Status columns use CHECK constraints, so invalid values are rejected.
--   * A NULL score means "not rated". It never means zero.
--   * SQLite only enforces foreign keys on connections that ran
--     PRAGMA foreign_keys = ON. gambit.db.connection.connect() always does.
--
-- What this schema cannot guarantee
--   Constraints check the shape of the data, not whether it is true. The code that
--   writes rows must still make sure that:
--     1. every observed_fact has a finding_evidence row pointing at a source,
--     2. every hypothesis has a finding_evidence row (a source or a supporting finding),
--     3. opportunities.problem_finding_id points at a finding whose kind is 'problem',
--     4. an opportunity only becomes 'qualified' when the minimum-evidence rules are met.
--        Those rules are not approved yet, so nothing here encodes them.
--
-- Deferred on purpose, because each needs a product decision that has not been made:
--   scoring model registry, per-criterion ratings, weights, eligibility thresholds,
--   business rankings and primary-opportunity selection.


-- Consulting catalog (reference data, loaded by seed_catalog.sql)

CREATE TABLE service_categories (
    id   TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE services (
    id          TEXT PRIMARY KEY,
    category_id TEXT NOT NULL REFERENCES service_categories (id),
    name        TEXT NOT NULL,
    description TEXT,
    status      TEXT NOT NULL DEFAULT 'planned'
                CHECK (status IN ('active', 'planned', 'retired')),
    UNIQUE (category_id, name)
);


-- Businesses

CREATE TABLE businesses (
    id             TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    primary_domain TEXT,
    industry       TEXT,
    location       TEXT,
    created_at     TEXT NOT NULL
);


-- Evidence sources and provenance: one row per retrieval or check attempt.
-- A repeat check of the same URL is a new row, so the history is kept.

CREATE TABLE sources (
    id                TEXT PRIMARY KEY,
    business_id       TEXT NOT NULL REFERENCES businesses (id),
    -- Web address, or a reference such as a file name for non-web sources.
    url               TEXT NOT NULL,
    final_url         TEXT,
    source_type       TEXT NOT NULL,
    collection_method TEXT NOT NULL
                      CHECK (collection_method IN
                             ('public_web_fetch', 'official_api', 'manual_review',
                              'user_supplied', 'client_export')),
    retrieved_at      TEXT NOT NULL,
    http_status       INTEGER,
    -- Result of a URL check. NULL when no check applies, for example manual review.
    outcome           TEXT
                      CHECK (outcome IN
                             ('reachable', 'unavailable', 'inconclusive', 'not_checked')),
    -- SHA-256 of the exact bytes that were examined. NULL when no content was hashed.
    content_sha256    TEXT
);

CREATE INDEX ix_sources_business ON sources (business_id);

-- The same observation (business, address, time and content) can be stored only once.
-- A different hash at the same address and time is a different observation, not a repeat.
CREATE UNIQUE INDEX ux_sources_observation
    ON sources (business_id, url, retrieved_at, content_sha256)
    WHERE content_sha256 IS NOT NULL;


-- Findings: what was observed and what is suspected.
--   tier  observed_fact     directly seen in a source
--         hypothesis        an unverified interpretation
--         client_validated  confirmed using data the client supplied (the link to a
--                           client authorization record is not built yet)
--   kind  signal            an observation, such as a page that returned an error
--         problem           a suspected business problem
--         impact            a possible effect on the business
--   Only a signal can be an observed_fact.
--   verification_status uses the T12 vocabulary. NULL means not checked yet. It says how
--   well evidence supports the statement and is separate from opportunity qualification.
--   signal_type and uncertainty are free text until their vocabularies are approved.
--   UNIQUE (id, business_id) looks redundant, but opportunities needs it as the target
--   of a two-column foreign key (see below).

CREATE TABLE findings (
    id                  TEXT PRIMARY KEY,
    business_id         TEXT NOT NULL REFERENCES businesses (id),
    tier                TEXT NOT NULL
                        CHECK (tier IN ('observed_fact', 'hypothesis', 'client_validated')),
    kind                TEXT NOT NULL
                        CHECK (kind IN ('signal', 'problem', 'impact')),
    signal_type         TEXT,
    statement           TEXT NOT NULL,
    verification_status TEXT
                        CHECK (verification_status IN
                               ('supported', 'partially_supported', 'contradicted',
                                'insufficient_evidence')),
    uncertainty         TEXT,
    produced_by_task    TEXT NOT NULL,
    created_at          TEXT NOT NULL,
    UNIQUE (id, business_id),
    CHECK (kind = 'signal' OR tier <> 'observed_fact')
);

CREATE INDEX ix_findings_business ON findings (business_id);

-- Links a finding to what supports it: either a source (with an optional short excerpt)
-- or another finding, such as a hypothesis resting on an observed fact. Exactly one.

CREATE TABLE finding_evidence (
    id                    TEXT PRIMARY KEY,
    finding_id            TEXT NOT NULL REFERENCES findings (id),
    source_id             TEXT REFERENCES sources (id),
    supporting_finding_id TEXT REFERENCES findings (id),
    excerpt               TEXT,
    CHECK ((source_id IS NULL) <> (supporting_finding_id IS NULL)),
    CHECK (supporting_finding_id IS NULL OR supporting_finding_id <> finding_id)
);

CREATE INDEX ix_finding_evidence_finding ON finding_evidence (finding_id);


-- Opportunities: one business x one suspected problem x one service.
-- A business can have many. The UNIQUE constraint rejects exact duplicates.
-- The two-column foreign key makes the problem finding belong to the same business.
--   match_status          T11 vocabulary.
--   qualification_status  research_queue  incomplete, kept for more research (default)
--                         qualified       minimum evidence met, may be scored
--                         human_review    escalated to a person
--                         excluded        not pursued (see status_reason)
--   evidence_confidence   how strong the evidence is. Kept apart from qualification_status
--                         and from any score. The label set is not approved (T10 only says
--                         "preliminary confidence level"), so this is free text.
--                         NULL means not assessed.

CREATE TABLE opportunities (
    id                   TEXT PRIMARY KEY,
    business_id          TEXT NOT NULL REFERENCES businesses (id),
    problem_finding_id   TEXT NOT NULL,
    service_id           TEXT NOT NULL REFERENCES services (id),
    match_status         TEXT NOT NULL
                         CHECK (match_status IN
                                ('matched', 'review_required', 'insufficient_information',
                                 'no_match')),
    qualification_status TEXT NOT NULL DEFAULT 'research_queue'
                         CHECK (qualification_status IN
                                ('research_queue', 'qualified', 'human_review', 'excluded')),
    evidence_confidence  TEXT,
    status_reason        TEXT,
    created_at           TEXT NOT NULL,
    UNIQUE (business_id, problem_finding_id, service_id),
    FOREIGN KEY (problem_finding_id, business_id) REFERENCES findings (id, business_id)
);


-- Opportunity scores: structure only. There are no weights, criteria or thresholds here,
-- because those are unapproved product decisions. total has no default and may be NULL.
-- A row is 'scored' exactly when it holds a number, so a missing score can never be 0.

CREATE TABLE opportunity_scores (
    opportunity_id        TEXT NOT NULL REFERENCES opportunities (id),
    scoring_model_version TEXT NOT NULL,
    status                TEXT NOT NULL CHECK (status IN ('scored', 'incomplete')),
    total                 REAL,
    status_reason         TEXT,
    created_at            TEXT NOT NULL,
    PRIMARY KEY (opportunity_id, scoring_model_version),
    CHECK ((status = 'scored') = (total IS NOT NULL))
);


-- Ingestion tables (Milestone 2)
--
-- The importer never edits an accepted business. A record that disagrees with one, or that
-- might be the same business as another, is recorded below for a person to review.

-- Provider-scoped external ids. (provider, external_id) identifies exactly one business.
-- Ids from different providers are never assumed to be the same entity. A human-approved
-- identity mapping is simply another row in this table.

CREATE TABLE business_identifiers (
    provider    TEXT NOT NULL,
    external_id TEXT NOT NULL,
    business_id TEXT NOT NULL REFERENCES businesses (id),
    created_at  TEXT NOT NULL,
    PRIMARY KEY (provider, external_id)
);

CREATE INDEX ix_business_identifiers_business ON business_identifiers (business_id);


-- Records that were stored or questioned, kept exactly as received (raw_json).
--   record_hash   fingerprint of the record after safe normalisation (whitespace, case,
--                 domain formatting). UNIQUE, so importing the same record again is a no-op.
--   retrieved_at  what the source said, or NULL if it said nothing.
--   received_at   when Gambit imported the record.
--   outcome       inserted  created the business
--                 conflict  matched an accepted business but differs from it

CREATE TABLE import_observations (
    id           TEXT PRIMARY KEY,
    run_id       TEXT NOT NULL,
    record_hash  TEXT NOT NULL UNIQUE,
    provider     TEXT,
    external_id  TEXT,
    source_url   TEXT,
    retrieved_at TEXT,
    source_file  TEXT,
    raw_json     TEXT NOT NULL,
    business_id  TEXT NOT NULL REFERENCES businesses (id),
    outcome      TEXT NOT NULL CHECK (outcome IN ('inserted', 'conflict')),
    received_at  TEXT NOT NULL,
    CHECK (external_id IS NULL OR provider IS NOT NULL)
);

CREATE INDEX ix_import_observations_business ON import_observations (business_id);


-- Questions for a person. The two partial unique indexes stop repeated imports from
-- opening the same pending question twice.
--   field_conflict      the incoming value differs from the accepted one, or the accepted
--                       one is blank. business_id is the accepted business.
--   possible_duplicate  a new business shares a normalised name or domain with an existing
--                       one. business_id is the existing business and related_business_id
--                       the new one. They are not merged.
--   existing_value and incoming_value keep the original text. incoming_key is its
--   normalised form, used only to recognise a repeat.

CREATE TABLE import_review_items (
    id                  TEXT PRIMARY KEY,
    kind                TEXT NOT NULL CHECK (kind IN ('field_conflict', 'possible_duplicate')),
    business_id         TEXT NOT NULL REFERENCES businesses (id),
    related_business_id TEXT REFERENCES businesses (id),
    observation_id      TEXT NOT NULL REFERENCES import_observations (id),
    field               TEXT NOT NULL
                        CHECK (field IN ('name', 'primary_domain', 'industry', 'location')),
    existing_value      TEXT,
    incoming_value      TEXT,
    incoming_key        TEXT,
    status              TEXT NOT NULL DEFAULT 'pending_review'
                        CHECK (status IN ('pending_review', 'resolved')),
    created_at          TEXT NOT NULL,
    CHECK ((kind = 'possible_duplicate') = (related_business_id IS NOT NULL))
);

CREATE UNIQUE INDEX ux_review_pending_conflict
    ON import_review_items (business_id, field, incoming_key)
    WHERE kind = 'field_conflict' AND status = 'pending_review';

CREATE UNIQUE INDEX ux_review_pending_duplicate
    ON import_review_items (business_id, related_business_id, field)
    WHERE kind = 'possible_duplicate' AND status = 'pending_review';


PRAGMA user_version = 3;
