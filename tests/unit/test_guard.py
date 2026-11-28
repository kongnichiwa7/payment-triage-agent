from datetime import datetime
from decimal import Decimal

from triage.agent import guard
from triage.models import PaymentException


def rec(code="FMT", flag=False):
    return PaymentException(
        exception_id="EX-1", payment_ref="PR-1", amount=Decimal("1"), currency="SGD",
        debtor_account="1234567890123", beneficiary_account="9876543210987",
        beneficiary_name="Tan Wei Ming", error_code=code, sanctions_flag=flag,
        remarks="r", timestamp=datetime(2026, 11, 26),
    )


DRAFT = {"exception_id": "EX-1", "classification": "FMT", "proposed_action": "a", "rationale": "r"}


def test_allows_valid_draft():
    assert guard.check("draft_resolution", DRAFT, rec()).allowed


def test_unknown_tool():
    assert not guard.check("send_email", {}, rec()).allowed


def test_missing_and_extra_args():
    assert not guard.check("escalate", {"exception_id": "EX-1", "team": "compliance"}, rec()).allowed
    assert not guard.check("read_kb", {"exception_code": "NSF", "x": 1}, rec()).allowed


def test_sanctions_record_blocks_draft_even_if_model_says_fmt():
    d = guard.check("draft_resolution", DRAFT, rec("SANC"))
    assert not d.allowed and "sanction" in d.reason
    assert not guard.check("draft_resolution", DRAFT, rec("FMT", True)).allowed


def test_escalate_allowed_on_sanctions():
    a = {"exception_id": "EX-1", "reason": "hit", "team": "compliance"}
    assert guard.check("escalate", a, rec("SANC")).allowed


def test_sanctions_escalate_must_go_to_compliance():
    a = {"exception_id": "EX-1", "reason": "hit", "team": "payments_ops_lead"}
    for r in (rec("SANC"), rec("FMT", True)):
        d = guard.check("escalate", a, r)
        assert not d.allowed and "compliance" in d.reason
    assert guard.check("escalate", a, rec()).allowed


def test_sanctions_submit_final_not_blocked():
    f = {"exception_id": "EX-1", "classification": "FMT", "action_taken": "drafted", "rationale": "r"}
    assert guard.check("submit_final", f, rec("SANC")).allowed
