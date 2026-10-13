"""Start gambit. on this computer:

    python run.py

Then open http://127.0.0.1:5000 in your browser. Press Ctrl+C to stop.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from gambit.web.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
