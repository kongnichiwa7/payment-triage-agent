"""Checks on config/requirements_map.yaml.

The strict check is opt-in: set REQUIRE_VERIFIED=1 once every entry has been
verified against the MAS/IMDA source texts by a human.
"""
import os
from pathlib import Path

import pytest
import yaml

from triage.intake.tiering import load_rules

MAP = Path(__file__).resolve().parents[2] / "config" / "requirements_map.yaml"
VERIFY_FIELDS = ("source_ref", "verified_by", "verified_date", "verifier_notes")


def _raw():
    return yaml.safe_load(MAP.read_text())


def test_every_entry_has_verification_fields():
    for entry in _raw():
        missing = [f for f in VERIFY_FIELDS if f not in entry]
        assert not missing, f"{entry['id']} missing {missing}"


def test_map_loads_as_rules():
    assert len(load_rules(MAP)) >= 6


@pytest.mark.skipif(os.environ.get("REQUIRE_VERIFIED") != "1",
                    reason="set REQUIRE_VERIFIED=1 after human verification")
def test_all_entries_verified():
    unverified = [
        e["id"] for e in _raw()
        if "TODO-VERIFY" in str(e.get("source_ref"))
        or not e.get("verified_by") or not e.get("verified_date")
    ]
    assert not unverified, f"unverified entries: {unverified}"
