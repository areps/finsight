"""Phase 3 commitment discovery: every owner decision on a candidate (FR-COM-16/17/22, INV-10).
Confirm creates a planning record only; merge links to an existing commitment; one-time / ignore close it;
a decided candidate can't be decided again; missing kind or cadence must be supplied by the owner."""

from datetime import date

import pytest
from sqlalchemy import func, select

from finsight.commitments import service as commitments
from finsight.commitments.models import CommitmentPaymentLink
from finsight.core.errors import AppError
from finsight.discovery import service as discovery
from finsight.ledger.models import Journal
from tests.test_phase3 import NOW, D, _cands, _charges, world  # noqa: F401


def _code(fn):
    with pytest.raises(AppError) as e:
        fn()
    return e.value.code


def _netflix(db, world):  # noqa: F811
    _charges(db, world["amex"], "NETFLIX.COM 866-579 SG", [55, 55, 55], date(2026, 8, 5), 31, merchant="Netflix")
    db.commit()
    discovery.run(db, NOW)
    (c,) = _cands(db)
    return c


@pytest.mark.req("FR-COM-16", "FR-COM-22", "INV-10")
def test_confirm_creates_planning_record_links_charges_and_posts_nothing(db, world):  # noqa: F811
    c = _netflix(db, world)
    jc = db.scalar(select(func.count()).select_from(Journal))
    out = discovery.confirm(db, c.id, {"category_code": "5490"}, NOW)
    assert out["linked_payments"] == 3 and "Nothing was posted" in out["note"]
    assert db.scalar(select(func.count()).select_from(Journal)) == jc
    com = commitments.get(db, __import__("uuid").UUID(out["commitment_id"]))
    assert com.source == "discovered" and com.settlement_path == "via_card"
    assert _code(lambda: discovery.confirm(db, c.id, {}, NOW)) == "candidate_decided"
    assert discovery.list_candidates(db, "all") and discovery.list_candidates(db) == []


@pytest.mark.req("FR-COM-09", "FR-COM-17")
def test_merge_into_existing_commitment(db, world):  # noqa: F811
    c = _netflix(db, world)
    com = commitments.create(
        db,
        kind="subscription",
        label="Streaming",
        settlement_path="via_card",
        cadence="monthly",
        start_date=date(2026, 8, 5),
        funding_account_id=world["amex"].id,
        due_day=5,
        expected_amount=D(55),
    )
    out = discovery.merge(db, c.id, com.id)
    assert out["commitment_id"] == str(com.id) and out["linked_payments"] >= 1
    assert db.scalar(select(func.count()).select_from(CommitmentPaymentLink)) == out["linked_payments"]


@pytest.mark.req("FR-COM-17")
def test_one_time_ignore_and_validation(db, world):  # noqa: F811
    c = _netflix(db, world)
    assert _code(lambda: discovery.ignore(db, c.id, "everything")) == "scope_invalid"
    discovery.ignore(db, c.id, "merchant")
    discovery.run(db, NOW)
    assert _cands(db) == []  # an ignored merchant isn't suggested again
    assert _code(lambda: discovery.one_time(db, c.id)) == "candidate_decided"
    assert _code(lambda: discovery.one_time(db, __import__("uuid").uuid4())) == "candidate_not_found"


@pytest.mark.req("FR-COM-07", "FR-COM-17")
def test_one_time_closes_and_unknown_kind_or_cadence_needs_the_owner(db, world):  # noqa: F811
    from finsight.discovery.models import CommitmentCandidate

    c = _netflix(db, world)
    c.proposed_kind, c.cadence = "unknown", None
    db.flush()
    assert _code(lambda: discovery.confirm(db, c.id, {}, NOW)) == "kind_required"
    assert _code(lambda: discovery.confirm(db, c.id, {"kind": "subscription"}, NOW)) == "cadence_required"
    discovery.one_time(db, c.id)
    assert db.get(CommitmentCandidate, c.id).status == "one_time"
    assert discovery.habits(db) == []
