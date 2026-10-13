"""Gambit financial statement importer (M4.1): common P&L CSV layouts -> gambit.books input.

Offline and deterministic. It recognises the layout, maps labels to the engine's categories,
keeps every value exact and traceable to its cell, and asks instead of guessing. The output is
canonical CSV for the existing engine, which is not changed. See ``README.md`` in this folder.
"""

from gambit.books_import.contracts import (
    Clarification,
    ImportLimits,
    ImportOptions,
    ImportResult,
    ImportStatus,
    Layout,
)
from gambit.books_import.importer import import_rows, import_statement, options_with_answers

__all__ = [
    "Clarification",
    "ImportLimits",
    "ImportOptions",
    "ImportResult",
    "ImportStatus",
    "Layout",
    "import_rows",
    "import_statement",
    "options_with_answers",
]
