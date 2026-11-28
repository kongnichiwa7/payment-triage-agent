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


def test_dates_not_masked():
    assert mask_text("on 2026-11-26 ok") == "on 2026-11-26 ok"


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
