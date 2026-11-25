"""Move this session's sandbox note after concurrent authors' entries."""
from pathlib import Path

path = Path(__file__).resolve().parents[1] / 'sandbox-fork' / 'SESSION-NOTES.md'
data = path.read_text(encoding='utf-8')
start = data.index('## 2026-10-14 · Codex · Raw-money rounding')
end = data.index('## 2026-10-13 19:34 PDT · Codex · Accuracy-first launch review', start)
note = data[start:end].strip()
rest = data[:start] + data[end:]
assert rest.count('## 2026-10-14 · Codex · Raw-money rounding') == 0
path.write_text(rest.rstrip() + '\n\n' + note + '\n', encoding='utf-8')
