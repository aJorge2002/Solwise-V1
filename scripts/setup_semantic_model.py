"""Set up the semantic ranking model for proposal matching (2026-12-19). Run once per computer, on purpose:

    python scripts/setup_semantic_model.py [--data-dir PATH]

Downloads only the pinned revision of sentence-transformers/all-MiniLM-L6-v2 (about 91 MB) into
<data folder>/models/all-MiniLM-L6-v2/<revision>, checks the weights' sha256, and stops. Needs the optional
"matching" dependencies (pip install -e ".[matching]"). Without it, matching ranks by shared words and says so.
The production image runs it at build time with --data-dir /opt/solwise and sets GAMBIT_SEMANTIC_MODEL_ROOT to match
(the mounted data volume would hide a model under /data).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gambit.db.connection import default_db_path  # noqa: E402
from gambit.outreach.proposal_semantic import MODEL_ID, MODEL_REVISION, setup_model  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", help="the app's data folder (default: the one the app uses)")
    args = parser.parse_args()
    data_dir = Path(args.data_dir) if args.data_dir else default_db_path().parent
    print(f"Setting up {MODEL_ID} at revision {MODEL_REVISION} in {data_dir}")
    target = setup_model(data_dir)
    print(f"Done: {target} (weights checked)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
