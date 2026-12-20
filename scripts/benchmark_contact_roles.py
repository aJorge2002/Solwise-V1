"""Check the top staff role across invented businesses. No live sites or personal data."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gambit.outreach.contacts import review
from gambit.outreach.htmlparse import parse

# Service, competing roles as printed, preferred role based on an evaluator's judgment.
CASES = [
    ("office cleaning", ["Finance Manager", "Operations Manager"], "Operations Manager"),
    ("HVAC repairs", ["Office Manager", "Facilities Director"], "Facilities Director"),
    ("roof replacement", ["Property Manager", "HR Director"], "Property Manager"),
    ("security cameras", ["Brand Director", "Facilities Manager"], "Facilities Manager"),
    ("payroll management", ["Finance Director", "Sales Manager"], "Finance Director"),
    ("annual tax filing", ["Office Manager", "CFO"], "CFO"),
    ("bookkeeping", ["Marketing Manager", "Accounting Manager"], "Accounting Manager"),
    ("staff recruitment", ["Operations Manager", "HR Manager"], "HR Manager"),
    ("leadership training", ["HR Director", "Facilities Director"], "HR Director"),
    ("website redesign", ["Finance Director", "Marketing Manager"], "Marketing Manager"),
    ("product photography", ["IT Manager", "Brand Manager"], "Brand Manager"),
    ("social media", ["Marketing Director", "CEO"], "Marketing Director"),
    ("event catering", ["Finance Director", "Events Manager"], "Events Manager"),
    ("fleet repairs", ["Brand Manager", "Operations Director"], "Operations Director"),
    ("software integration", ["Sales Director", "CTO"], "CTO"),
    ("managed IT support", ["IT Manager", "HR Manager"], "IT Manager"),
    ("network monitoring", ["Facilities Manager", "Technology Director"], "Technology Director"),
    ("refrigeration maintenance", ["Sales Manager", "Facilities Manager"], "Facilities Manager"),
    ("office supplies", ["HR Manager", "Procurement Director"], "Procurement Director"),
    ("printed brochures", ["Property Manager", "Marketing Director"], "Marketing Director"),
]


def main():
    correct = supported = 0
    for service, roles, target in CASES:
        # Require the same correct result when order is reversed, so ties cannot win by luck.
        picks = []
        for order in (roles, roles[::-1]):
            html = "".join(f"<p>{name}, {role}</p>" for name, role in zip(["Jo Moss", "Pam Bay"], order))
            rows = review([parse("https://cedar.test/staff", html)], "Cedar", service)["contacts"]
            picks.append(rows[0]["title"] if rows else "")
        hit = all(role == target for role in picks)
        supported += int(all(picks))
        correct += int(hit)
        if not hit:
            print(f"{service}: wanted {target}, got {picks}")
    print(f"Staff suggested on {supported}/{len(CASES)}. Preferred role ranked first in both orders: {correct}/{len(CASES)}.")


if __name__ == "__main__":
    main()
