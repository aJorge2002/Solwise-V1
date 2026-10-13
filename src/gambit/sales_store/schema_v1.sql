-- sales.db version 1 (M6). Owner-scoped sales uploads. Never holds emails, phones, addresses or card digits.
PRAGMA user_version = 1;

CREATE TABLE sales_uploads (
  upload_id       TEXT PRIMARY KEY,
  owner_id        TEXT NOT NULL,
  business_ref    TEXT,
  kind            TEXT NOT NULL CHECK (kind IN ('detail', 'summary')),
  layout          TEXT,
  layout_label    TEXT,
  matching_source TEXT NOT NULL CHECK (matching_source IN ('layout', 'owner', 'ai_confirmed')),
  source_sha256   TEXT NOT NULL,
  matching_json   TEXT NOT NULL,
  date_from       TEXT NOT NULL,
  date_to         TEXT NOT NULL,
  rows_read       INTEGER NOT NULL,
  rows_left_out   INTEGER NOT NULL,
  created_at      TEXT NOT NULL
);
CREATE INDEX sales_uploads_owner ON sales_uploads (owner_id, business_ref);

CREATE TABLE customers (
  customer_id   INTEGER PRIMARY KEY,
  owner_id      TEXT NOT NULL,
  business_ref  TEXT,
  code          INTEGER NOT NULL,
  display_name  TEXT,
  UNIQUE (owner_id, business_ref, code)
);
CREATE UNIQUE INDEX customers_name ON customers (owner_id, business_ref, display_name) WHERE display_name IS NOT NULL;

CREATE TABLE sales_lines (
  upload_id     TEXT NOT NULL REFERENCES sales_uploads (upload_id) ON DELETE CASCADE,
  line_no       INTEGER NOT NULL,
  source_row    INTEGER NOT NULL,
  sale_date     TEXT,
  period_start  TEXT,
  period_end    TEXT,
  amount        TEXT NOT NULL,
  gross_amount  TEXT,
  discount      TEXT,
  tax           TEXT,
  tip           TEXT,
  refund        INTEGER NOT NULL DEFAULT 0,
  quantity      TEXT,
  unit_price    TEXT,
  item          TEXT,
  item_category TEXT,
  order_id      TEXT,
  channel       TEXT,
  location      TEXT,
  customer_id   INTEGER REFERENCES customers (customer_id),
  PRIMARY KEY (upload_id, line_no)
);
CREATE INDEX sales_lines_customer ON sales_lines (customer_id);
