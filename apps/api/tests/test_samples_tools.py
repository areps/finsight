"""Real-sample tools (docs/qa/real-sample-workflow.md): private, local, counts-only evidence, owner-verified truth.
Uses a synthetic document in a throw-away folder under the git-ignored data/ — never a real statement."""

import json
import shutil
import uuid

import pytest

from finsight.imports import samples
from tests import synthetic as s


@pytest.fixture
def root():
    r = samples.REPO / "data" / f".test-samples-{uuid.uuid4().hex[:8]}"
    (r / "maybank_savings").mkdir(parents=True)
    yield r
    shutil.rmtree(r, ignore_errors=True)


@pytest.mark.req("FR-ACC-04", "FR-IMP-21", "FR-IMP-22")
def test_no_samples_is_not_run_never_pass(root):
    text = samples.render(samples.check(root))
    assert "NOT RUN" in text and "NOT claimed" in text


@pytest.mark.req("FR-IMP-18", "FR-IMP-08d")
def test_check_reports_counts_only_and_ignores_unverified_truth(root):
    spec = s.october_bank()
    doc = root / "maybank_savings" / "2026-10.pdf"
    doc.write_bytes(s.render(spec))
    t = samples.truth_draft(doc)
    assert json.loads(t.read_text())["verified"] is False
    r = samples.check(root)[0]
    assert (r.truth, r.accuracy, r.label) == ("unverified", {}, "maybank_savings #1")
    text = samples.render([r])
    for secret in ("GRAB", "SALARY", "1,200.00", "5000.00", "1234", "2026-10"):
        assert secret not in text  # no descriptions, amounts, account digits or file names in the evidence
    data = json.loads(t.read_text())
    data["verified"] = True  # the owner checked every row
    t.write_text(json.dumps(data))
    r = samples.check(root)[0]
    assert r.truth == "verified" and r.accuracy["amount"] == 100.0
    assert r.supported is False  # a synthetic/reference parser never meets the support bar
    assert "meeting the support bar (supported parser, all checks pass, 100% vs verified truth): 0" in samples.render(
        [r]
    )
    with pytest.raises(FileExistsError):
        samples.truth_draft(doc)  # an owner-verified truth is never overwritten


@pytest.mark.req("FR-IMP-19", "C1")
def test_redaction_masks_numbers_and_owner_strings_but_keeps_amounts_and_dates():
    fake_card = "-".join(
        ["5123", "4567", "8901", "2345"]
    )  # built at runtime so the repo never holds a card-like literal
    out = samples.redact(f"ALI BIN ABU  Acc {fake_card} ref 99887766 01/10/2026 1,234.50 25.00", ["Ali bin Abu"])
    assert "[REDACTED]" in out and "5123" not in out and "99887766" not in out
    assert "01/10/2026" in out and "1,234.50" in out and "25.00" in out


@pytest.mark.req("FR-IMP-19")
def test_tools_refuse_a_folder_git_would_track(tmp_path, monkeypatch):
    outside = samples.REPO / "apps" / f".not-ignored-{uuid.uuid4().hex[:6]}"
    outside.mkdir()
    try:
        with pytest.raises(samples.SamplesNotPrivate):
            samples.guard_private(outside)
    finally:
        shutil.rmtree(outside)
