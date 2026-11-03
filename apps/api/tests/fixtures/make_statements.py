"""Regenerate the committed golden statement fixtures (synthetic only). Run from apps/api:
    PYTHONPATH=src:. .venv/bin/python tests/fixtures/make_statements.py
Golden tests parse these committed bytes, so a parser change that alters any result is caught."""

import json
from pathlib import Path

from tests import synthetic as s

ROOT = Path(__file__).parent / "statements"
PASSWORD = "synthetic-pdf-pw"  # fixture-only password for a synthetic PDF


def write(rel: str, data: bytes, truth: dict | None = None) -> None:
    p = ROOT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    if truth is not None:
        p.with_name(p.stem + ".truth.json").write_text(json.dumps(truth, indent=1) + "\n")


def main() -> None:
    bank, card = s.october_bank(), s.october_card()
    b, c = s.render(bank), s.render(card)
    write("reference_bank/oct_text.pdf", b, bank.truth())
    write("reference_bank/oct_scan.pdf", s.scanned_pdf(b), bank.truth())
    write("reference_bank/oct_photo.jpg", s.image(b, "JPEG"), bank.truth())
    write(
        "reference_bank/oct_photo_degraded.jpg",
        s.image(b, "JPEG", dpi=150, skew=0.8, noise=90, quality=55),
        bank.truth(),
    )
    write(
        "reference_card/oct_photo_degraded.jpg",
        s.image(c, "JPEG", dpi=150, skew=-0.6, noise=90, quality=55),
        card.truth(),
    )
    write("reference_bank/oct_encrypted.pdf", s.encrypt(b, PASSWORD), {**bank.truth(), "password": PASSWORD})
    write("reference_bank/oct_balances.csv", s.bank_csv(bank), bank.truth())
    write("reference_bank/oct_no_balances.csv", s.bank_csv(bank, balances=False), bank.truth())
    write("reference_card/oct_text.pdf", c, card.truth())
    write("reference_card/oct_scan.pdf", s.scanned_pdf(c), card.truth())
    # planted faults (no truth file: not part of the accuracy run, used by validation tests)
    write("faults/bank_broken_running_balance.pdf", s.render(s.october_bank(break_running_at=5)))
    write("faults/card_fee_subtotal_mismatch.pdf", s.render(s.october_card(wrong_printed={"FEES": "12.00"})))
    write("faults/bank_missing_page.pdf", s.render(s.october_bank(rows_per_page=4, drop_page=2)))
    write("faults/bank_layout_drift.pdf", s.render(s.october_bank(drift=True)))
    msav, mcard = s.maybank_october_savings(), s.maybank_october_card()
    t_sav, t_card = msav.truth(), mcard.truth()
    for ln in t_sav["lines"]:
        ln["description"] += " SYNTHETIC REF"  # Maybank wraps counterparty/reference onto the next line
    for ln in t_card["lines"]:
        ln["description"] += " KUALA LUMPUR MY"  # merchant location column
    write("maybank_savings_replica/oct.pdf", s.maybank_savings_pdf(msav), t_sav)
    write("maybank_card_replica/oct.pdf", s.maybank_card_pdf(mcard), t_card)
    two = s.maybank_october_2cards()
    t_two = {"lines": [ln for _, spec in two for ln in spec.truth()["lines"]]}
    for ln in t_two["lines"]:
        ln["description"] += " KUALA LUMPUR MY"  # merchant location column
    write("maybank_2cards_replica/oct.pdf", s.maybank_2cards_pdf(two), t_two)
    uob = s.uob_september()
    write("uob_card_replica/sep.pdf", s.uob_card_pdf(uob, fx={3: ("USD", "10.00")}), uob.truth())
    cards = s.alliance_october()
    t_all = {"lines": [ln for _, spec in cards for ln in spec.truth()["lines"]]}
    write("alliance_card_replica/oct.pdf", s.alliance_card_pdf(cards), t_all)
    pay = Path(__file__).parent / "payslips"
    pay.mkdir(exist_ok=True)
    (pay / "sep.pdf").write_bytes(s.payslip_pdf(s.september_payslip()))


if __name__ == "__main__":
    main()
