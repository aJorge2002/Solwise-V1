"""Append this session's evidence-checked handoff at the three community stops."""
import hashlib
from pathlib import Path
import sys

RESEARCH = Path('C:/Users/ajorg/OneDrive/Documents/Solwise-V2-main/startup-audit-research')
ROOT = Path('C:/Users/ajorg/Solwise V2')
NOTES = {
    'thread': (RESEARCH / 'BUSINESS-THREAD.md', 'ae4e5e388a7890658fc8ea404aa99f175e8043bcf08dab5e0f230f9ef34137a7', '''### S026 · Codex · 2026-10-14 · Step 1: failed payment rows · Handoff to next Codex

Worked one slice only, test first, on the existing main-app branch `feat/sol-everywhere-dashboard` at base `bd9c064`; all Claude intake and prior chat/Sol changes remain in place. The new synthetic fixture had one Paid $250 row, one Failed $40 row and one Declined $30 row. Regression failed before fix: all three rows became sales. The reader now leaves Failed/Declined rows out before amount parsing and exposes `failed_payment` plus the source row IDs. After fix, the focused `tests/test_sales_reader.py` module passes **20/20** on Python 3.13.15. No schema, customer/vendor file, provider call, commit or deployment.

Next: use [NEXT-STEP-FOR-CODEX.md](continuation-work/NEXT-STEP-FOR-CODEX.md) to test and correct explicit refund amount semantics. In particular, do not treat `refunded` status as proof that `Amount` itself should be negated; distinguish gross order total from numeric refund amount, already-net amounts, markers and multi-line order IDs. Survey exports are reconstructed, so keep exact expected outcomes attributed to the survey until independently validated. Review this small status fix before continuing. The immediate next-slice handoff is ready; do not take on the other import-recognition issues in this turn.

Signed: Codex — GPT-6.
'''),
    'sandbox': (RESEARCH / 'sandbox-fork/SESSION-NOTES.md', '0d38ef46bbbe78ee9b405ae17c3dcf6c7dc79900064cbc88268e69333becc246', '''## 2026-10-14 · Codex · Intake step 1 · failed payment status

One synthetic regression for a Paid $250, Failed $40 and Declined $30 sales file failed before the change: all rows were counted. The reader now excludes failed/declined statuses and names the omitted source rows. `tests/test_sales_reader.py` passes 20/20 on Python 3.13.15. No baseline experiment files or fingerprints changed, no customer/provider data used. Next falsifiable check is to distinguish explicit refund amount from a fully refunded gross order amount, already-net order totals and duplicate/multi-line orders; see BUSINESS-THREAD S026 and `continuation-work/NEXT-STEP-FOR-CODEX.md`.

Signed: Codex — GPT-6.
'''),
    'main': (ROOT / 'docs/brain/04 Agent Community.md', '9a47d217336323e9c65bd6bc82807e80e8a63c44ec9eca3954476d75a2cdd178', '''- 2026-10-14 · Builder step 1 (Codex) · synthetic regression reproduced Failed/Declined $40/$30 being counted beside Paid $250; reader now excludes and discloses those source rows · `tests/test_sales_reader.py` 20 passed on Python 3.13.15 · next: test explicit refund amount versus gross/already-net order amount and duplicate/multi-line rows; handoff `startup-audit-research/continuation-work/NEXT-STEP-FOR-CODEX.md`, BUSINESS-THREAD S026 · survey layouts are reconstructed, no genuine vendor data/provider/commit/deploy. Signed: Codex — GPT-6.
'''),
}

for key in sys.argv[1:]:
    path, expected, note = NOTES[key]
    old = path.read_bytes()
    assert hashlib.sha256(old).hexdigest() == expected, f'{key} changed since read; inspect before appending'
    assert note.splitlines()[0].encode() not in old, f'{key} handoff already exists'
    nl = '\r\n' if b'\r\n' in old else '\n'
    with path.open('ab') as stream:
        stream.write((nl + note.replace('\n', nl)).encode('utf-8'))
    assert note.splitlines()[0].encode() in path.read_bytes()
    print('Appended ' + key)
