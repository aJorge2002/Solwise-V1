"""Runs the JavaScript unit tests (tests/js/) with Node's built-in test runner, so that
`python -m pytest -q` stays the one command for the whole suite. No npm packages are used.
Skipped, with the reason shown, when Node is not installed."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="Node.js is not installed; the JavaScript unit tests were not run")
def test_javascript_unit_tests_pass():
    files = sorted(str(p) for p in (ROOT / "tests" / "js").glob("*.test.cjs"))
    assert files, "no JavaScript test files found"
    result = subprocess.run([NODE, "--test", *files], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]
