from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal

from triage.agent.pii import TokenMap, mask_text, tokenise
from triage.models import PaymentException


def _exc(**over) -> PaymentException:
    base = dict(
        exception_id="EX-1",
        payment_ref="PR-1",
        amount=Decimal("1250.50"),
        currency="SGD",
        debtor_account="1234567890123",
        beneficiary_account="9876543210987",
        beneficiary_name="Tan Wei Ming",
        error_code="INV_ACC",
        sanctions_flag=False,
        remarks="Please check",
        timestamp=datetime(2026, 11, 26, 10, 0, 0),
    )
    base.update(over)
    return PaymentException(**base)


def test_tokenised_payload_has_no_raw_accounts_or_name():
    payload, tmap = tokenise(_exc())
    text = json.dumps(payload)
    for raw in ("1234567890123", "9876543210987", "Tan Wei Ming"):
        assert raw not in text
    assert "ACC_TOKEN_1 (****0123)" in text
    assert "ACC_TOKEN_2 (****0987)" in text
    assert "NAME_TOKEN_1" in text
    assert isinstance(tmap, TokenMap)


def test_same_raw_value_same_token():
    payload, _ = tokenise(_exc(beneficiary_account="1234567890123"))
    assert payload["debtor_account"] == payload["beneficiary_account"]


def test_account_number_in_remarks_is_masked():
    payload, _ = tokenise(_exc(remarks="Customer says acct 5555666677778888 is right"))
    assert "5555666677778888" not in payload["remarks"]
    assert "****8888" in payload["remarks"]


def test_spaced_and_dashed_account_in_remarks_is_masked():
    payload, _ = tokenise(_exc(remarks="try 1234 5678 9012 or 4321-8765-2109"))
    assert "1234 5678 9012" not in payload["remarks"]
    assert "5678 9012" not in payload["remarks"]
    assert "4321-8765-2109" not in payload["remarks"]
    assert "****9012" in payload["remarks"]
    assert "****2109" in payload["remarks"]


def test_name_in_remarks_replaced_case_insensitively():
    payload, _ = tokenise(_exc(remarks="pay TAN WEI MING today"))
    assert "TAN WEI MING" not in payload["remarks"]
    assert "NAME_TOKEN_1" in payload["remarks"]


def test_payload_is_json_serialisable():
    payload, _ = tokenise(_exc())
    json.dumps(payload)
    assert payload["amount"] == "1250.50"


def test_token_map_repr_hides_values():
    _, tmap = tokenise(_exc())
    r = repr(tmap)
    assert "Tan Wei Ming" not in r and "1234567890123" not in r
    assert "Tan Wei Ming" not in str(tmap)


import pytest


@pytest.mark.parametrize(
    "text,raw",
    [
        ("acct 12345678901234567890 x", "12345678901234567890"),
        ("acct1234567890123 x", "1234567890123"),
        ("acct_1234567890123", "1234567890123"),
        ("ref 1234-5678-90123", "1234-5678-90123"),
        ("ref 12 3456 7890", "12 3456 7890"),
    ],
)
def test_account_variants_masked(text, raw):
    out = mask_text(text)
    assert raw not in out
    assert "****" in out


def test_mask_uses_last4_of_digits():
    assert mask_text("12 3456 7890") == "****7890"


def test_payment_ref_left_raw():
    payload, _ = tokenise(_exc(payment_ref="PR-20261126"))
    assert payload["payment_ref"] == "PR-20261126"


@pytest.mark.parametrize(
    "text",
    ["Tan, Wei Ming paid", "WEI MING TAN paid", "tan   wei\nming paid", "ask Wei about it", "Ming, Tan Wei"],
)
def test_name_variants_masked(text):
    _, tmap = tokenise(_exc())
    out = mask_text(text, tmap)
    for part in ("tan", "wei", "ming"):
        assert part not in out.lower().replace("name_token_1", "")


@pytest.mark.parametrize(
    "raw,last4",
    [
        ("1234567890.12", "0.12"),
        ("1234.5678.9012", "9012"),
        ("1234-56-78", "5678"),
        ("1234-56-78 90", "7890"),
        ("2026-11-26 1234", "1234"),
        ("1234  5678 90", "7890"),
        ("1234\n5678 90", "7890"),
        ("1234\t5678\t90", "7890"),
    ],
)
def test_failsafe_separators_and_exemptions(raw, last4):
    out = mask_text(f"x {raw} y")
    assert out.startswith("x ****") and out.endswith(" y")
    digits = "".join(c for c in raw if c.isdigit())
    assert out == f"x ****{digits[-4:]} y"


def test_unknown_number_under_any_text_masked_but_known_values_protected():
    exc = _exc(payment_ref="PR-20261126001", amount=Decimal("1234567890.50"))
    payload, tmap = tokenise(exc)
    assert payload["payment_ref"] == "PR-20261126001"
    out = mask_text(
        "ref PR-20261126001 amt 1234567890.50 at 2026-11-26T10:00:00 other 5555666677778888", tmap
    )
    assert "PR-20261126001" in out and "1234567890.50" in out
    assert "2026-11-26T10:00:00" in out
    assert "5555666677778888" not in out and "****8888" in out


def test_protected_value_cannot_hide_adjacent_digits():
    exc = _exc(payment_ref="PR-20261126001", amount=Decimal("10"))
    _, tmap = tokenise(exc)
    out = mask_text("1234 567 10", tmap)
    assert "1234 567" not in out


import pytest  # noqa: E402


@pytest.mark.parametrize("name,part", [("Ng Kai Wen", "Ng"), ("Li Mei", "Li")])
def test_two_letter_name_part_masked_alone(name, part):
    payload, _ = tokenise(_exc(beneficiary_name=name, remarks=f"Confirm with {part} before release"))
    assert part not in payload["remarks"].split()
    assert "NAME_TOKEN_1" in payload["remarks"]


@pytest.mark.parametrize("sep", ["/", "_", ",", " "])
def test_account_split_by_extra_separators_masked(sep):
    raw = f"1234{sep}5678 9012"
    out = mask_text(f"acct {raw} please")
    assert raw not in out and "1234" not in out and "5678" not in out
    assert "****9012" in out


@pytest.mark.parametrize("sep", ["  ", ",,", " ,", "/ ", "_-", "   "])
def test_protected_value_cannot_hide_digits_across_repeated_separators(sep):
    _, tmap = tokenise(_exc(amount=Decimal("1250.50")))
    out = mask_text(f"1234567{sep}1250.50", tmap)
    assert "1234567" not in out and "123" not in out
    out2 = mask_text(f"1250.50{sep}1234567", tmap)
    assert "1234567" not in out2


@pytest.mark.parametrize("written", ["148,788.02", "148788.02", "148 788.02"])
def test_record_amount_readable_in_any_common_format(written):
    _, tmap = tokenise(_exc(amount=Decimal("148788.02")))
    out = mask_text(f"Do not retry payment (USD {written}) to the same account", tmap)
    assert written in out


def test_formatted_amount_still_cannot_hide_adjacent_account_digits():
    _, tmap = tokenise(_exc(amount=Decimal("148788.02")))
    assert "1234567" not in mask_text("1234567 148,788.02", tmap)
