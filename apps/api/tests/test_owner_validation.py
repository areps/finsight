"""Phase 2 G2 conditions 2 and 3 (owner decision 2026-11-01).
- C2: the owner validates extraction in the review screen (rows beside the source page, corrections in place, no
  JSON); accuracy is then measured against what the owner confirmed — independent of the parser's own output.
- C3: a multi-card statement keeps one combined card liability, with each row's card kept for reporting and
  matching, and visible on the transaction's source evidence."""

import pytest

from finsight.reports import integrity
from tests import synthetic as s
from tests.test_api_security import client, login, write_headers  # noqa: F401
from tests.test_imports_e2e import api, import_doc, work  # noqa: F401

D = s.D


@pytest.fixture
def card(api):  # noqa: F811
    return api.post(
        "/accounts",
        {"kind": "credit_card", "nickname": "Alliance", "opening_balance": "420.00", "opening_date": "2026-09-17"},
    )["id"]


def _alliance(api, card):  # noqa: F811
    _, st = import_doc(api, s.alliance_card_pdf(s.alliance_october()), "alliance.pdf", account_id=card)
    assert st["readiness"] == "ready", st["validation"]
    return st


@pytest.mark.req("FR-IMP-08d", "FR-IMP-18", "FR-IMP-13", "G2-C2")
def test_owner_checks_rows_against_the_page_and_accuracy_counts_their_corrections(api, card):  # noqa: F811
    st = _alliance(api, card)
    assert st["owner_validation"]["rows_checked"] == 0 and st["owner_validation"]["verified_at"] is None
    assert api.get("/imports/accuracy") == []  # nothing verified → nothing claimed

    # can't verify before every row and the header are checked
    api.post(f"/statements/{st['id']}/owner-verify", expect=409)

    # the owner spots a wrong description on one row and fixes it in place (no JSON)
    bad = st["lines"][2]
    api.send("PATCH", f"/statement-lines/{bad['id']}", json={"description": "SYNTH MART SHAH ALAM"})
    st = api.get(f"/statements/{st['id']}")
    fixed = next(ln for ln in st["lines"] if ln["id"] == bad["id"])
    assert fixed["changed_fields"] == ["description"] and fixed["owner_check"] is None

    # page by page: "every unchecked row on this page matches the document"
    for page in st["owner_validation"]["unchecked_pages"]:
        st = api.post(f"/statements/{st['id']}/check-rows", {"page": page})
    assert st["owner_validation"]["rows_checked"] == st["owner_validation"]["rows"]
    # a wrong check needs a field or a note
    api.put(f"/statements/{st['id']}/header-check", {"result": "wrong"}, expect=422)
    st = api.put(f"/statements/{st['id']}/header-check", {"result": "ok"})
    st = api.post(f"/statements/{st['id']}/owner-verify")
    acc = st["owner_validation"]["accuracy"]
    n = st["counts"]["rows"]
    assert acc["rows_truth"] == n and acc["rows_wrong"] == 1 and acc["rows_correct"] == n - 1
    assert acc["fields_wrong"] == 1 and acc["rows_missed"] == 0 and acc["header_fields_wrong"] == []

    [rep] = api.get("/imports/accuracy")
    assert rep["parser_id"] == "alliance.card.v1" and rep["statements"] == 1 and rep["rows_wrong"] == 1
    assert rep["supported_flag"] is False  # verified accuracy is evidence; it doesn't flip support by itself

    # any later edit withdraws the verification until re-checked
    api.send("PATCH", f"/statement-lines/{fixed['id']}", json={"description": "SYNTH MART"})
    assert api.get(f"/statements/{st['id']}")["owner_validation"]["verified_at"] is None
    assert api.get("/imports/accuracy") == []


@pytest.mark.req("FR-IMP-08d", "G2-C2")
def test_missed_and_spurious_rows_count_against_accuracy(api, card):  # noqa: F811
    st = _alliance(api, card)
    first = st["lines"][0]
    api.post(f"/statement-lines/{first['id']}/remove", {"reason": "not on the statement"})
    api.post(
        f"/statements/{st['id']}/lines",
        {"txn_date": "2026-10-05", "description": "ROW THE PARSER MISSED", "amount": "1.00", "direction": "debit"},
    )
    st = api.post(f"/statements/{st['id']}/check-rows", {})
    api.put(f"/statements/{st['id']}/header-check", {"result": "wrong", "fields": ["due_date"]})
    acc = api.post(f"/statements/{st['id']}/owner-verify")["owner_validation"]["accuracy"]
    assert acc["rows_missed"] == 1 and acc["rows_spurious"] == 1 and acc["header_fields_wrong"] == ["due_date"]
    assert float(acc["row_accuracy"]) < 100


@pytest.mark.req("G2-C3", "FR-UI-08", "FR-CC-01")
def test_combined_card_liability_keeps_per_card_attribution(api, card, db):  # noqa: F811
    st = _alliance(api, card)
    cards = st["cards"]
    assert len(cards) == 2 and sum(c["rows"] for c in cards) == st["counts"]["rows"]
    printed = st["printed"]["card_debit_totals"]
    assert {c["card"]: D(c["debits"]) for c in cards} == {k: D(x) for k, x in printed.items()}
    for ln in st["lines"]:
        action = "spend" if ln["direction"] == "debit" else "refund"  # posting semantics aren't under test here
        api.put(f"/statement-lines/{ln['id']}/decision", {"action": action, "params": {"category_code": "5130"}})
    out = api.post(f"/statements/{st['id']}/post", {})
    assert out["status"] == "posted"
    # one combined liability: both cards' rows sit on the one card account …
    acct = api.get(f"/accounts/{card}")
    opening = sum((spec.opening for _, spec in s.alliance_october()), D(0))
    closing = sum((spec.closing for _, spec in s.alliance_october()), D(0))
    assert D(out["closing_balance"]) == closing and opening == D("420.00")
    assert acct["id"] == card
    # … while every transaction still says which card it was on, from its source evidence
    for ln in out["lines"]:
        tx = api.get(f"/transactions/{ln['event_id']}")
        assert [src["card"] for src in tx["sources"]] == [ln["card"]]
    assert integrity.run_checks(db) == []
