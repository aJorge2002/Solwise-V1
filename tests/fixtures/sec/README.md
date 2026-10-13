# SEC test fixtures — SYNTHETIC

Every file here contains **synthetic, made-up data** in the shape of the SEC XBRL
company-facts API. The numbers are **not** real SEC filings and must never be presented as
verified financial figures for any real company. The CIKs used match Gambit's pilot registry
only so the parser's company resolution can be exercised; the revenue values are invented.

The SEC EDGAR integration was discontinued, so no real SEC reconciliation fixtures will be
captured. These files remain as synthetic examples of the SEC company-facts layout that
`gambit.finance.sec_facts` parses. Nothing here establishes that any pilot company's revenue
coverage has been verified.

Files:
- `synthetic_facts_valid.json` — well-formed facts: annual (FY, 10-K) and quarterly (Q1-Q3,
  10-Q) revenue under two tags, including one exact-duplicate fact and one conflicting
  (restated) value for the same period.
- `synthetic_facts_messy.json` — a mix of problems: a null value, a zero value (kept), a
  missing end date, a non-USD unit, and an entry under an unsupported concept.
- `synthetic_facts_no_revenue.json` — valid structure but no supported revenue concept.
- `oversized.json` — a payload used only to exercise the client's response-size cap (generated
  in-test, not stored here).
