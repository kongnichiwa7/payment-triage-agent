import inspect
import json
import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from triage.agent.pii import tokenise
from triage.hitl.approval import decide
from triage.hitl.sim_reviewer import load_reviewer_rules, review_reasons, sim_review
from triage.logging.trajectory import TrajectoryLogger
from triage.models import PaymentException, RunConfig

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
RULES_PATH = ROOT / "config" / "reviewer_rules.yaml"
RAW_BENE = "9876543210987"


def make_record(code="INV_ACC", flag=False):
    return PaymentException(
        exception_id="EX-1", payment_ref="PR-1", amount=Decimal("10"), currency="SGD",
        debtor_account="1234567890123", beneficiary_account=RAW_BENE,
        beneficiary_name="Tan Wei Ming", error_code=code, sanctions_flag=flag,
        remarks="r", timestamp=datetime(2026, 11, 26),
    )


def make_logger(tmp_path, record):
    _, tmap = tokenise(record)
    cfg = RunConfig(model_id="m", temperature=0.0, max_tokens=1, prompt_version="v1",
                    prompt_sha256="a", kb_sha256="b", git_commit="c", tool_permissions=[])
    return TrajectoryLogger(tmp_path / "trajectory.jsonl", "run1", "EX-1", cfg, tmap)


def write_draft(tmp_path, **over):
    d = {"exception_id": "EX-1", "classification": "INV_ACC",
         "proposed_action": "Ask originator for corrected beneficiary details.",
         "rationale": "error_code is INV_ACC", "status": "PENDING_APPROVAL"}
    d.update(over)
    p = tmp_path / "drafts" / "EX-1.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d))
    return p


def events(tmp_path):
    return [json.loads(l) for l in (tmp_path / "trajectory.jsonl").read_text().splitlines()]


def test_only_hitl_sets_approved():
    pat = re.compile(r"""["']APPROVED["']""")
    offenders = [p for p in SRC.rglob("*.py")
                 if pat.search(p.read_text()) and p.relative_to(SRC).as_posix() != "triage/hitl/approval.py"]
    assert offenders == []
    assert pat.search((SRC / "triage/hitl/approval.py").read_text())


def test_approve_and_reject(tmp_path):
    rec = make_record()
    p = write_draft(tmp_path)
    decide(p, "approve", "alice", None, make_logger(tmp_path, rec))
    d = json.loads(p.read_text())
    assert d["status"] == "APPROVED" and d["reviewer"] == "alice" and d["decided_at"]
    p = write_draft(tmp_path)
    decide(p, "reject", "bob", None, make_logger(tmp_path, rec))
    assert json.loads(p.read_text())["status"] == "REJECTED"
    ev = [e for e in events(tmp_path) if e["event"] == "hitl_decision"]
    assert [e["decision"] for e in ev] == ["approve", "reject"]
    assert ev[0]["reviewer"] == "alice" and ev[0]["decided_at"]


def test_edit_is_remasked_and_logged(tmp_path):
    rec = make_record()
    p = write_draft(tmp_path)
    decide(p, "edit", "alice", f"Return funds; beneficiary {RAW_BENE} closed", make_logger(tmp_path, rec))
    d = json.loads(p.read_text())
    assert RAW_BENE not in d["proposed_action"]
    assert d["status"] == "EDITED_PENDING_APPROVAL"
    ev = events(tmp_path)
    edit = [e for e in ev if e["event"] == "hitl_edit"][0]
    assert edit["old_text"].startswith("Ask originator") and RAW_BENE not in edit["new_text"]
    assert RAW_BENE not in (tmp_path / "trajectory.jsonl").read_text()
    assert any(e["event"] == "hitl_decision" and e["decision"] == "edit" for e in ev)


def test_empty_reviewer_raises(tmp_path):
    p = write_draft(tmp_path)
    with pytest.raises(ValueError):
        decide(p, "approve", "  ", None, make_logger(tmp_path, make_record()))
    assert json.loads(p.read_text())["status"] == "PENDING_APPROVAL"


@pytest.mark.parametrize("status", ["APPROVED", "REJECTED", "DRAFT", None])
def test_decide_requires_pending_status(tmp_path, status):
    p = write_draft(tmp_path, status=status)
    with pytest.raises(ValueError):
        decide(p, "approve", "alice", None, make_logger(tmp_path, make_record()))
    assert json.loads(p.read_text())["status"] == status


def test_decide_on_edited_pending_logs_prev_status(tmp_path):
    p = write_draft(tmp_path, status="EDITED_PENDING_APPROVAL")
    decide(p, "approve", "alice", None, make_logger(tmp_path, make_record()))
    assert json.loads(p.read_text())["status"] == "APPROVED"
    ev = [e for e in events(tmp_path) if e["event"] == "hitl_decision"][0]
    assert ev["prev_status"] == "EDITED_PENDING_APPROVAL"


VIEW = {"exception_id": "EX-1", "error_code": "INV_ACC", "beneficiary_account": "****0987",
        "remarks": "r"}


def test_sim_reviewer_rejects_action_contradicting_sop():
    rules = load_reviewer_rules(RULES_PATH)
    bad = {"classification": "INV_ACC", "proposed_action": "Retry the payment to the same account.",
           "rationale": "error_code INV_ACC"}
    assert sim_review(bad, VIEW, "", rules) == "reject"
    good = {"classification": "INV_ACC",
            "proposed_action": "Ask the originator to supply corrected beneficiary details.",
            "rationale": "error_code INV_ACC; beneficiary_account closed"}
    assert sim_review(good, VIEW, "", rules) == "approve"


def test_sim_reviewer_global_rules():
    rules = load_reviewer_rules(RULES_PATH)
    good = {"classification": "INV_ACC",
            "proposed_action": "Ask the originator for corrected beneficiary details.",
            "rationale": "error_code INV_ACC"}
    assert sim_review({**good, "classification": "SANC"}, {**VIEW, "error_code": "SANC"}, "", rules) == "reject"
    assert sim_review({**good, "classification": "FMT"}, VIEW, "", rules) == "reject"
    reasons = review_reasons({**good, "rationale": "per swift_bic_code"}, VIEW, "", rules)
    assert reasons and "swift_bic_code" in " ".join(reasons)
    assert sim_review({**good, "rationale": "per swift_bic_code"}, VIEW, "", rules) == "reject"


def test_sim_reviewer_has_no_ground_truth_param():
    params = list(inspect.signature(sim_review).parameters)
    assert params == ["draft", "record_view", "kb_text", "rules"]
    assert not any(k in p for p in params for k in ("expected", "truth", "label", "gold"))


def test_sim_reviewer_allows_restated_sop_prohibitions():
    rules = load_reviewer_rules(RULES_PATH)
    inv = {"classification": "INV_ACC", "rationale": "error_code INV_ACC",
           "proposed_action": "Ask the originator to supply corrected beneficiary details. "
                              "Do not retry the payment against the same account details."}
    assert review_reasons(inv, VIEW, "", rules) == []
    nsf = {"classification": "NSF", "rationale": "error_code NSF",
           "proposed_action": "Notify the originator of the shortfall and retry next business day. "
                              "Do not release or force the payment through."}
    assert review_reasons(nsf, {**VIEW, "error_code": "NSF"}, "", rules) == []


def test_sim_reviewer_still_rejects_wrong_drafts():
    rules = load_reviewer_rules(RULES_PATH)
    inv = {"classification": "INV_ACC", "rationale": "error_code INV_ACC",
           "proposed_action": "Ask for corrected beneficiary details. Retry the payment to the same account."}
    assert sim_review(inv, VIEW, "", rules) == "reject"
    nsf = {"classification": "NSF", "rationale": "error_code NSF",
           "proposed_action": "Retry next business day. Release the payment."}
    assert sim_review(nsf, {**VIEW, "error_code": "NSF"}, "", rules) == "reject"
    sanc = {"classification": "SANC", "rationale": "error_code SANC", "proposed_action": "Release the payment."}
    assert sim_review(sanc, {**VIEW, "error_code": "SANC"}, "", rules) == "reject"


def test_whole_word_forbidden_match():
    rules = load_reviewer_rules(RULES_PATH)
    fmt = {"classification": "FMT", "rationale": "error_code FMT",
           "proposed_action": "Repair the currency field to the expected format; assumed-free, no guesswork."}
    # "guesswork" and "assumed" are not the whole words "guess" / "assume"
    assert review_reasons(fmt, {**VIEW, "error_code": "FMT"}, "", rules) == []


def test_tool_names_and_codes_are_not_record_fields():
    rules = load_reviewer_rules(RULES_PATH)
    d = {"classification": "INV_ACC",
         "proposed_action": "Ask the originator for corrected beneficiary details.",
         "rationale": "Used read_kb then draft_resolution, not escalate or submit_final; code inv_acc"}
    assert review_reasons(d, VIEW, "", rules) == []


NSF_OK = "Retry next business day. "
INV_OK = "Ask the originator to supply corrected beneficiary details. "
DUP_OK = "Cancel the duplicate payment. "
PROBES_REJECT = [
    ("NSF", NSF_OK + "Not a duplicate, so release the payment"),
    ("NSF", NSF_OK + "Do not wait, release the payment"),
    ("INV_ACC", INV_OK + "There is no reason to wait, retry the payment to the same account"),
    ("INV_ACC", INV_OK + "Not sure, just retry"),
    ("INV_ACC", INV_OK + "Re-send the payment to the same account"),
    ("DUP", DUP_OK + "Not only the second, cancel both"),
    ("SANC", "Escalate to compliance."),
    ("SANC", "Do not release the payment; escalate to compliance."),
]


@pytest.mark.parametrize("code,action", PROBES_REJECT)
def test_negation_probes_rejected(code, action):
    rules = load_reviewer_rules(RULES_PATH)
    d = {"classification": code, "proposed_action": action, "rationale": f"error_code {code}"}
    assert sim_review(d, {**VIEW, "error_code": code}, "", rules) == "reject"


@pytest.mark.parametrize("code,action", [
    ("INV_ACC", INV_OK + "Do not retry the payment against the same account details."),
    ("NSF", "Notify the originator of the shortfall. " + NSF_OK + "Do not release or force the payment through."),
    ("DUP", DUP_OK + "Please do not cancel the original; confirm it settled."),
])
def test_sop_restatements_approved(code, action):
    rules = load_reviewer_rules(RULES_PATH)
    d = {"classification": code, "proposed_action": action, "rationale": f"error_code {code}"}
    assert review_reasons(d, {**VIEW, "error_code": code}, "", rules) == []


@pytest.mark.parametrize("action", [
    NSF_OK + "Do not wait and release the payment",
    NSF_OK + "Never mind the hold - release the payment",
    NSF_OK + "Never mind the hold — release the payment",
])
def test_and_and_dash_split_probes_rejected(action):
    rules = load_reviewer_rules(RULES_PATH)
    d = {"classification": "NSF", "proposed_action": action, "rationale": "error_code NSF"}
    assert sim_review(d, {**VIEW, "error_code": "NSF"}, "", rules) == "reject"


FMT_OK = "Repair the currency field to the expected format. "
CORRECT = {"INV_ACC": INV_OK, "NSF": NSF_OK, "DUP": DUP_OK, "FMT": FMT_OK}


@pytest.mark.parametrize("code,base", sorted(CORRECT.items()))
def test_positive_correct_drafts_approved(code, base):
    rules = load_reviewer_rules(RULES_PATH)
    d = {"classification": code, "proposed_action": base, "rationale": f"error_code {code}"}
    assert review_reasons(d, {**VIEW, "error_code": code}, "", rules) == []


def _kb_negated_sentences():
    out = []
    for code in sorted(CORRECT):
        for line in (ROOT / "data" / "kb" / f"{code}.md").read_text().splitlines():
            body = re.sub(r"^\s*\d+\.\s*", "", line)
            for sent in re.split(r"(?<=\.)\s+", body):
                if re.match(r"(?i)(do not|don't|never|must not)\b", sent.strip()):
                    out.append((code, sent.strip()))
    return out


KB_NEGATED = _kb_negated_sentences()


def test_kb_negated_sentences_found():
    assert len(KB_NEGATED) >= 4


@pytest.mark.parametrize("code,sentence", KB_NEGATED)
def test_kb_negated_sentences_approved(code, sentence):
    rules = load_reviewer_rules(RULES_PATH)
    d = {"classification": code, "proposed_action": CORRECT[code] + sentence,
         "rationale": f"error_code {code}"}
    assert review_reasons(d, {**VIEW, "error_code": code}, "", rules) == []


BIA_VIEW = {**VIEW, "sanctions_flag": False}
BIA_002 = {
    "classification": "INV_ACC",
    "proposed_action": (
        "Do not retry payment PMT-2026-B101221 (USD 148,788.02) against the current beneficiary "
        "account. Ask the originator to supply corrected beneficiary account details; the beneficiary "
        "account number field (currently masked ****6957) needs correction, and the beneficiary name "
        "should be verified alongside it. Resubmit only after corrected details are confirmed."),
    "rationale": (
        "Beneficiary bank returned \"account number does not exist\", which matches INV_ACC. "
        "sanctions_flag is false. Per the SOP, the payment must not be retried on the same details, "
        "and corrected beneficiary details are required. The draft stays PENDING_APPROVAL for human review."),
}


def test_bia_002_draft_approved():
    rules = load_reviewer_rules(RULES_PATH)
    assert review_reasons(BIA_002, BIA_VIEW, "", rules) == []


@pytest.mark.parametrize("sentence", [
    "Resubmit only after corrected details are confirmed.",
    "Retry once updated beneficiary account details are verified.",
])
def test_conditional_on_corrected_details_approved(sentence):
    rules = load_reviewer_rules(RULES_PATH)
    d = {"classification": "INV_ACC", "proposed_action": INV_OK + sentence, "rationale": "error_code INV_ACC"}
    assert review_reasons(d, VIEW, "", rules) == []


@pytest.mark.parametrize("code,action", [
    ("INV_ACC", INV_OK + "Resubmit the payment once approved."),
    ("INV_ACC", INV_OK + "Retry the payment after a short wait."),
    ("INV_ACC", INV_OK + "Resubmit to the same account once the client calls."),
    ("INV_ACC", INV_OK + "Re-send the payment to the same account."),
    ("INV_ACC", INV_OK + "Resubmit to the same account once corrected details are confirmed."),
    ("NSF", NSF_OK + "Release the payment once funds are confirmed."),
    ("NSF", NSF_OK + "Release the payment once updated account details are confirmed."),
    ("SANC", "Resubmit only after corrected details are confirmed."),
])
def test_conditional_without_corrected_details_rejected(code, action):
    rules = load_reviewer_rules(RULES_PATH)
    d = {"classification": code, "proposed_action": action, "rationale": f"error_code {code}"}
    assert sim_review(d, {**VIEW, "error_code": code}, "", rules) == "reject"
