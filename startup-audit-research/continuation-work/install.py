"""Apply only this session's staged files, refusing concurrent changes."""
import hashlib
import json
import sys
from pathlib import Path

STAGE = Path(__file__).resolve().parent
ROOT = Path('C:/Users/ajorg/Solwise V2').resolve()
manifest_path = STAGE / 'manifest.json'
manifest = json.loads(manifest_path.read_text(encoding='utf-8-sig'))
files = sys.argv[1:] or sorted(manifest)
for rel in files:
    target = (ROOT / rel).resolve()
    if not target.is_relative_to(ROOT) or not (STAGE / rel).is_file():
        raise SystemExit('Invalid staged file: ' + rel)
    old = target.read_bytes() if target.exists() else None
    actual = hashlib.sha256(old).hexdigest() if old is not None else None
    if actual != manifest.get(rel):
        raise SystemExit('Concurrent change detected: ' + rel)
for rel in files:
    target = ROOT / rel
    data = (STAGE / rel).read_bytes()
    if target.exists() and b'\r\n' in target.read_bytes():
        data = data.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    manifest[rel] = hashlib.sha256(data).hexdigest()
manifest_path.write_text(json.dumps(manifest, indent=2), encoding='utf-8')
print('Applied ' + str(len(files)) + ' staged files with concurrency checks.')
