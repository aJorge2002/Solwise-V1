"""Read supplied fictional P&Ls locally; emit only checks and aggregate results, never raw rows."""
import csv
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, "C:/Users/ajorg/Solwise V2/src")
from gambit.books_import import ImportOptions, import_statement
from gambit.books.report import analyze_csv


def amount(text):
    text = text.strip().replace(",", "").replace("$", "").replace("−", "-")
    if not text:
        return None
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    return Decimal(text)


def verify(name):
    data = (Path("C:/Users/ajorg/AppData/Local/Temp") / name).read_bytes()
    rows = list(csv.reader(data.decode("utf-8-sig").splitlines()))
    header = next(i for i, row in enumerate(rows) if row and row[0].strip().lower() == "account")
    periods = rows[header][1:7]
    currencies = {row[7].strip().upper() for row in rows[header + 1:] if len(row) >= 8 and row[0].strip()}
    assert currencies == {'USD'}, currencies
    source = {row[0].strip().casefold(): [amount(v) for v in row[1:7]]
              for row in rows[header + 1:] if len(row) >= 7 and row[0].strip()}
    blanks = [(label, periods[i]) for label, values in source.items() for i, val in enumerate(values) if val is None]
    expected = {}
    printed_failures = []
    for i, period in enumerate(periods):
        get = lambda label: source[label][i]
        net = get("gross sales") - get("discounts and returns")
        gross = net - get("cost of goods sold")
        categories = [get(label) for label in ("payroll", "rent", "software", "shipping")]
        categories.append(get("marketing" if "marketing" in source else "advertising & promotions"))
        opex = sum(categories, Decimal(0)) if all(v is not None for v in categories) else None
        operating = gross - opex if opex is not None else None
        before_tax = operating - get("interest expense") if operating is not None else None
        profit = before_tax - get("income tax") if before_tax is not None else None
        expected[period] = {"net_revenue": net, "gross_profit": gross, "operating_expenses": opex,
                            "operating_profit": operating, "profit_before_tax": before_tax, "net_profit": profit}
        for formula, label in (("net_revenue", "net revenue"), ("gross_profit", "gross profit"),
                               ("operating_expenses", "total operating expenses"), ("operating_profit", "operating profit"),
                               ("profit_before_tax", "profit before tax"), ("net_profit", "net profit")):
            value = expected[period][formula]
            if value is not None and value != get(label):
                printed_failures.append((period, formula))
    results = {"file": name, "blanks": blanks, "printed_identity_discrepancies": printed_failures, "stages": []}
    for stage, options in (("default", ImportOptions()), ("usd_unit", ImportOptions(currency="USD", unit_scale=1)),
                           ("complete", ImportOptions(currency="USD", unit_scale=1, statement_complete=True))):
        imp = import_statement(data, options)
        entry = {"stage": stage, "status": str(imp.status), "questions": [q.id for q in imp.clarifications]}
        if imp.canonical_csv:
            report = analyze_csv(imp.canonical_csv)
            comparison = []
            mismatches = []
            for metric in report.metrics:
                formula = metric.formula_id.split(".")[0]
                if formula not in next(iter(expected.values())):
                    continue
                # Engine period ids encode the ISO boundaries; match the first seven characters after P.
                period = metric.period_id[1:8]
                if period not in expected:
                    continue
                key = expected[period][formula]
                value = Decimal(metric.value.minor) / 100 if metric.value is not None and hasattr(metric.value, "minor") else None
                comparison.append({"period": period, "metric": formula, "expected": str(key), "actual": str(value),
                                   "status": metric.status.value})
                if (stage == "complete" or "Messy" not in name or value is not None) and value != key:
                    mismatches.append((period, formula, str(key), str(value)))
            entry.update(compared=len(comparison), net_profit=[c for c in comparison if c['metric'] == 'net_profit'],
                         missing=[(c['period'], c['metric']) for c in comparison if c['actual'] == 'None'], discrepancies=mismatches,
                         issue_codes=sorted(set(issue.error_code for issue in report.issues)))
        results["stages"].append(entry)
    return results


if __name__ == "__main__":
    results = [verify(name) for name in ("Solwise_PL_01_Profitable.csv", "Solwise_PL_02_Loss_Making.csv", "Solwise_PL_03_Messy.csv")]
    assert not any(r['printed_identity_discrepancies'] for r in results)
    assert not any(s.get('discrepancies') for r in results for s in r['stages'])
    evidence = Path(__file__).with_name('independent-pl-results.json')
    evidence.write_text(json.dumps(results, indent=2), encoding='utf-8')
    for result in results:
        print(json.dumps({'file': result['file'], 'blanks': result['blanks'],
                          'stages': [{k: v for k, v in s.items() if k not in ('net_profit',)} for s in result['stages']]}))
    print('PASS: independent known arithmetic and partial-state comparisons; evidence:', evidence)
