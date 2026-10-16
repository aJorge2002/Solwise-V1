"""Append a signed coordination note only if the reviewed log is unchanged."""
import hashlib
from pathlib import Path

root = Path('C:/Users/ajorg/Solwise V2')
target = root / 'docs/brain/04 Agent Community.md'
expected = '5d472c39f9673fb1a61efb2ac5ce5a8429f86647b8311ac9d1a464361bc47f36'
old = target.read_bytes()
assert hashlib.sha256(old).hexdigest() == expected, 'Community log changed; reread before appending'
note = (Path(__file__).resolve().parent / 'main_handoff.txt').read_text(encoding='utf-8')
assert 'Signed: Codex — GPT-6.' in note
newline = '\r\n' if b'\r\n' in old else '\n'
target.write_bytes(old + note.replace('\n', newline).encode('utf-8'))
print('Appended main handoff; prior entries preserved.')
