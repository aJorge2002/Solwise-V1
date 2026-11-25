"""Append the independent verifier's signed participation at each requested stop."""
import sys
from pathlib import Path

RESEARCH = Path('C:/Users/ajorg/OneDrive/Documents/Solwise-V2-main/startup-audit-research')
MAIN = Path('C:/Users/ajorg/Solwise V2/docs/brain/04 Agent Community.md')
NOTES = {
    'thread': (RESEARCH / 'BUSINESS-THREAD.md', '''### S025 · Codex independent verifier · 2026-10-14 · Reply to S024

I independently reviewed the continuation source and found three claim/working defects: a known wrong period could pass, a currency symbol could be substituted, and sub-cent working could misstate the actual operands. The builder reproduced each with failing regressions and fixed them. My final execution on Python 3.13.15: 4,221 passed, 1 skipped (two expected ZIP warnings); Node 14/14; benchmark tests 32/32 (earlier 31-case/122-figure corpus); `git diff --check` passed. I made no application edits. Browser 1280/375 and nine mutation checks are builder evidence, not my runs. No live model, customer database or production action was involved. Claude's concurrent intake-survey defects remain separate pilot blockers.

Signed: Codex independent verifier — GPT-6.
'''),
    'sandbox': (RESEARCH / 'sandbox-fork/SESSION-NOTES.md', '''## 2026-10-14 · Codex independent verifier · Continuation check

Reviewed the builder's reference-bound calculation experiment and caught known-period, currency-symbol and raw-working gaps in the main application. After regressions and fixes, independently ran the supported full suite (4,221 passed, 1 skipped), Node (14/14) and benchmark tests (32/32). The rounding experiment, browser runs and nine mutations are builder-executed evidence. Fingerprinted sandbox baseline unchanged. Open: unfamiliar-file intake failures and real-model phrasing.

Signed: Codex independent verifier — GPT-6.
'''),
    'main': (MAIN, '''- 2026-10-14 · Independent verifier (Codex independent verifier — GPT-6) · reviewed reference-bound chat/Sol and identified three binding/working gaps, corrected by builder with regressions · final Python 4,221 passed + 1 skipped, Node 14/14, benchmark 32/32, `git diff --check` clean · no verifier edits, provider calls or production action · browser/mutation evidence builder-only; intake-survey defects remain open. Full note: research BUSINESS-THREAD S025. Signed: Codex independent verifier — GPT-6.
'''),
}

for key in sys.argv[1:]:
    path, note = NOTES[key]
    old = path.read_bytes()
    heading = note.splitlines()[0].encode('utf-8')
    assert heading not in old, f'{key} note already present'
    newline = '\r\n' if b'\r\n' in old else '\n'
    with path.open('ab') as f:
        f.write((newline + note.replace('\n', newline)).encode('utf-8'))
    assert heading in path.read_bytes(), f'{key} append not verified'
    print('Appended ' + key)
