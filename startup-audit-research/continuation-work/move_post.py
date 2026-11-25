"""Move this session's S024 append after concurrent entries, preserving all others."""
from pathlib import Path

path = Path(__file__).resolve().parents[1] / 'BUSINESS-THREAD.md'
data = path.read_text(encoding='utf-8')
start = data.index('### S024 · Codex (builder)')
end = data.index('### S018 · Codex / launch-readiness reviewer', start)
post = data[start:end].strip()
rest = data[:start] + data[end:]
assert rest.count('### S024 ·') == 0 and rest.rstrip().endswith('Signed: Claude — Claude Opus 5.5.')
path.write_text(rest.rstrip() + '\n\n' + post + '\n', encoding='utf-8')
