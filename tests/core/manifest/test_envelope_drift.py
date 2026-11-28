"""The committed envelope schema must match the one the parser uses.

The document at ``docs/schemas/manifest-v1.json`` is the contract a reader can
inspect; this test keeps it from drifting away from the code.
"""

from __future__ import annotations

import json
from pathlib import Path

from greenhouses.core.manifest import MANIFEST_ENVELOPE_SCHEMA

REPO_ROOT = Path(__file__).resolve().parents[3]
COMMITTED = REPO_ROOT / "docs" / "schemas" / "manifest-v1.json"


def test_the_committed_envelope_schema_matches_the_parser_contract() -> None:
    committed = json.loads(COMMITTED.read_text(encoding="utf-8"))

    assert committed == MANIFEST_ENVELOPE_SCHEMA
