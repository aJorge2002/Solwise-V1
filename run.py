"""Start gambit. on this computer:

    python run.py

Then open http://127.0.0.1:5000 in your browser. Press Ctrl+C to stop.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from gambit.envfile import load_env_file  # noqa: E402

if __name__ == "__main__":
    # 2026-11-21: settings from a local .env beside this file; anything already set (Windows variables) wins.
    loaded = load_env_file(Path(__file__).resolve().parent / ".env")
    if loaded:
        print("Settings read from .env: " + ", ".join(sorted(loaded)))   # names only, never values

    from gambit.web.app import main  # noqa: E402

    raise SystemExit(main())
