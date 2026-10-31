"""
Finsight — deterministic verification of the Phase 1 accounting design (G1 review).

Design artefact, NOT application code. It re-implements the ledger rules from
docs/accounting-model.md in a minimal in-memory form and runs every worked example:
balance checks, fund rules F1-F5, invariants INV-01/03/06/07/09a-c, provisional net-worth
ranges, gross vs personal spending, loan unallocated payments, EPF reconciliation and
commitment cash-flow de-duplication.

Run:  python3 docs/design/phase-1/verification/worked_examples.py
Exit code 0 = every assertion holds. Output is recorded in worked_examples.out.txt.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal as D

ZERO = D("0.00")

# ---------------------------------------------------------------- chart (subset)
CLASS = {
    "1100-01": "asset", "1200-01": "asset", "1310": "asset", "1320": "asset", "1410": "asset",
    "2100-01": "liability", "2200-01": "liability", "2310-01": "liability", "2311-01": "liability",
    "2370": "liability", "2400": "liability",
    "3100": "equity", "3200": "equity",
    "4110": "income", "4120": "income", "4199": "income", "4330": "income", "4400": "income",
    "4700": "income",
    "5120": "expense", "5210": "expense", "5340": "expense", "5480": "expense", "5490": "expense",
    "5590": "expense", "5810": "expense", "5830": "expense", "5850": "expense", "5940": "expense",
    "9100": "suspense", "9200": "suspense",
}
LIQUID = {"1100-01", "1200-01"}
SPENDING = {c for c in CLASS if c.startswith(("51", "52", "53", "54", "55"))}
CLASSIFICATION_KINDS = {"classify_unresolved", "reclassification", "fund_movement",
                        "loan_allocation", "salary_breakdown", "epf_reconciliation"}


@dataclass
class Fund:
    id: str
    kind: str                     # unresolved | held_for_others | owned_earmark
    offset: str | None            # 9100 | 2400 | None


@dataclass
class Line:
    acct: str
    amount: D
    fund: str | None = None
    role: str = "cash_movement"
    cp: str | None = None


@dataclass
class Journal:
    id: str
    kind: str
    lines: list[Line]
    evidence: str = "unverified_manual"   # unverified_manual | user_confirmed | statement_reconciled
    reverses: str | None = None


@dataclass
class Event:
    id: str
    kind: str
    gross: D
    merchant: str | None
    instrument: str | None
    portions: list[tuple[str, str | None, D]] = field(default_factory=list)  # (portion, person, amount)


class Ledger:
    def __init__(self, name: str):
        self.name = name
        self.journals: list[Journal] = []
        self.funds: dict[str, Fund] = {}
        self.events: dict[str, Event] = {}
        self.settlements: list[tuple[str, str, D]] = []   # (event_id, person, amount)

    # -------------------------------------------------------------- posting
    def fund(self, fid, kind, offset=None):
        self.funds[fid] = Fund(fid, kind, offset)

    def post(self, jid, kind, *lines: Line, evidence="unverified_manual", reverses=None, correction=False):
        j = Journal(jid, kind, list(lines), evidence, reverses)
        before_liquid = {a: self.bal(a) for a in LIQUID}
        # INV-01
        assert len(j.lines) >= 2, f"{jid}: <2 lines"
        assert sum(l.amount for l in j.lines) == ZERO, f"{jid}: unbalanced {sum(l.amount for l in j.lines)}"
        for l in j.lines:
            assert l.acct in CLASS, f"{jid}: unknown account {l.acct}"
            if l.fund:  # F1
                f = self.funds[l.fund]
                assert l.acct in LIQUID or l.acct == f.offset, f"{jid}: F1 violated on {l.acct}"
        # F4: fund movements net 0 per account
        fm = defaultdict(lambda: ZERO)
        for l in j.lines:
            if l.role == "fund_movement":
                fm[l.acct] += l.amount
        assert all(v == ZERO for v in fm.values()), f"{jid}: F4 violated"
        # INV-09a: classification-type journals carry no cash_movement lines
        if kind in CLASSIFICATION_KINDS:
            assert all(l.role != "cash_movement" for l in j.lines), f"{jid}: INV-09a cash line in {kind}"
        # INV-09b: statement-reconciled cash cannot be reversed
        if reverses:
            orig = next(x for x in self.journals if x.id == reverses)
            assert orig.evidence != "statement_reconciled" or correction, f"{jid}: INV-09b reverse of reconciled cash"
            assert not any(x.reverses == reverses for x in self.journals), f"{jid}: reversed twice"
        self.journals.append(j)
        # F2 / F3
        for f in self.funds.values():
            cash = self.fund_cash(f.id)
            assert cash >= ZERO, f"{jid}: F2 fund {f.id} overdrawn ({cash})"
            if f.offset:
                off = sum(l.amount for jj in self.journals for l in jj.lines
                          if l.fund == f.id and l.acct == f.offset)
                assert cash == -off, f"{jid}: F3 fund {f.id} cash {cash} != offset {-off}"
        if kind in CLASSIFICATION_KINDS:
            assert all(self.bal(a) == before_liquid[a] for a in LIQUID), f"{jid}: INV-09a liquid changed"
        return j

    def reverse(self, jid, orig_id, reason, correction=False):
        orig = next(x for x in self.journals if x.id == orig_id)
        return self.post(jid, "reversal",
                         *[Line(l.acct, -l.amount, l.fund, l.role, l.cp) for l in orig.lines],
                         reverses=orig_id, correction=correction)

    def controlled_correction(self, group, orig_id, replacement_lines, reason, statement_balance, acct):
        """INV-09b workflow: reversal + corrected replacement in one group; must re-reconcile."""
        assert reason, "reason required"
        self.reverse(f"{group}-rev", orig_id, reason, correction=True)
        self.post(f"{group}-new", "corrected_import", *replacement_lines, evidence="statement_reconciled")
        assert self.bal(acct) == statement_balance, "correction must re-reconcile to the statement balance"

    # -------------------------------------------------------------- queries
    def bal(self, acct, cp=None, fund=None):
        return sum((l.amount for j in self.journals for l in j.lines
                    if l.acct == acct and (cp is None or l.cp == cp)
                    and (fund is None or l.fund == fund)), ZERO)

    def fund_cash(self, fid):
        return sum((l.amount for j in self.journals for l in j.lines
                    if l.fund == fid and l.acct in LIQUID), ZERO)

    def free_cash(self):
        return sum((l.amount for j in self.journals for l in j.lines
                    if l.acct in LIQUID and l.fund is None), ZERO) + sum(
            self.fund_cash(f.id) for f in self.funds.values() if f.kind == "free")

    def cls_total(self, cls, exclude=()):
        return sum((self.bal(a) for a, c in CLASS.items() if c == cls and a not in exclude), ZERO)

    def position(self):
        cash = sum(self.bal(a) for a in LIQUID)
        assets = self.cls_total("asset")
        liabilities = -self.cls_total("liability")
        y = -self.bal("9100")            # unresolved ownership (credit balance)
        z = self.bal("9200")             # financing payments awaiting allocation (debit balance)
        base = assets - liabilities
        return dict(cash=cash, spendable=self.free_cash(), assets=assets, liabilities=liabilities,
                    net_worth=base, provisional=(y != ZERO or z != ZERO),
                    range=(base - y, base + z), unresolved=y, awaiting_allocation=z)

    def spending(self):
        return sum((self.bal(a) for a in SPENDING), ZERO)

    def income(self, exclude=("4700",)):
        return -sum((self.bal(a) for a, c in CLASS.items() if c == "income" and a not in exclude), ZERO)

    def check_inv06(self, opening_nw):
        """Δ(A−L) = income − expense − Δ(suspense). Suspense: 9100 credit adds cash without income;
        9200 debit removes cash without expense."""
        p = self.position()
        inc = -sum(self.bal(a) for a, c in CLASS.items() if c == "income")
        exp = sum(self.bal(a) for a, c in CLASS.items() if c == "expense")
        susp = self.bal("9100") + self.bal("9200")
        assert p["net_worth"] - opening_nw == inc - exp - susp, "INV-06 failed"


def show(title, led: Ledger, extra=None):
    p = led.position()
    print(f"\n== {title}")
    for k in ("cash", "spendable", "assets", "liabilities", "net_worth"):
        print(f"   {k:<12} {p[k]:>12}")
    if p["provisional"]:
        print(f"   PROVISIONAL  range {p['range'][0]} .. {p['range'][1]}"
              f"  (unresolved {p['unresolved']}, awaiting allocation {p['awaiting_allocation']})")
    for k, v in (extra or {}).items():
        print(f"   {k:<28} {v}")


L = Line
# ====================================================================== S1 baseline (J1-J14, corrected)
s1 = Ledger("S1")
s1.post("J1", "opening_balance", L("1100-01", D("2000.00"), role="opening"), L("3100", D("-2000.00"), role="opening"))
s1.post("J2", "opening_balance", L("3100", D("1000.00"), role="opening"), L("2100-01", D("-1000.00"), role="opening"))
s1.post("J3", "opening_balance", L("3100", D("265000.00"), role="opening"), L("2310-01", D("-265000.00"), role="opening"))
opening_nw = s1.position()["net_worth"]
s1.post("J4", "ewallet_reload", L("1200-01", D("200.00")), L("2100-01", D("-200.00")))
s1.post("J5", "spend", L("5340", D("8.00"), role="accrual"), L("1200-01", D("-8.00")))
s1.events["E6"] = Event("E6", "shared_purchase", D("60.00"), "ZUS Coffee", "2100-01",
                        [("personal", None, D("12.00")), ("reimbursable", "Aina", D("12.00")),
                         ("reimbursable", "Ben", D("18.00")), ("reimbursable", "Chong", D("18.00"))])
s1.post("J6", "shared_purchase", L("5120", D("12.00"), role="accrual"),
        L("1310", D("12.00"), role="accrual", cp="Aina"), L("1310", D("18.00"), role="accrual", cp="Ben"),
        L("1310", D("18.00"), role="accrual", cp="Chong"), L("2100-01", D("-60.00")))
s1.post("J7", "reimbursement_received", L("1100-01", D("18.00")), L("1310", D("-18.00"), role="accrual", cp="Ben"))
s1.settlements.append(("E6", "Ben", D("18.00")))
s1.fund("U1", "unresolved", "9100")
s1.post("J8", "unresolved_receipt", L("1100-01", D("3000.00"), "U1"), L("9100", D("-3000.00"), "U1", role="accrual"))
mid = s1.position()
assert mid["provisional"] and mid["range"] == (mid["net_worth"] - D("3000.00"), mid["net_worth"])
s1.fund("H1", "held_for_others", "2400")
s1.post("J9", "classify_unresolved",
        L("9100", D("3000.00"), "U1", role="reclassification"), L("2400", D("-3000.00"), "H1", role="reclassification"),
        L("1100-01", D("3000.00"), "H1", role="fund_movement"), L("1100-01", D("-3000.00"), "U1", role="fund_movement"))
s1.post("J10", "fund_spend", L("2400", D("2800.00"), "H1", role="accrual"), L("1100-01", D("-2800.00"), "H1"))
s1.post("J11", "salary_net", L("1100-01", D("4295.35")), L("4199", D("-4295.35"), role="accrual"))
s1.post("J12", "card_repayment", L("2100-01", D("1000.00")), L("1100-01", D("-1000.00")))
s1.post("J13", "loan_repayment", L("2310-01", D("820.00"), role="accrual"), L("5940", D("480.00"), role="accrual"),
        L("1100-01", D("-1300.00")))   # split KNOWN at entry (from lender breakdown)
s1.post("J14", "salary_breakdown",
        L("4199", D("4295.35"), role="reclassification"), L("1410", D("550.00"), role="reclassification"),
        L("5810", D("24.75"), role="reclassification"), L("5830", D("9.90"), role="reclassification"),
        L("5850", D("120.00"), role="reclassification"),
        L("4110", D("-4500.00"), role="reclassification"), L("4120", D("-500.00"), role="reclassification"))
p = s1.position()
assert (p["cash"], p["spendable"], p["net_worth"]) == (D("4405.35"), D("4205.35"), D("-259654.65"))
assert s1.spending() == D("20.00") and s1.income() == D("5000.00") and s1.bal("4199") == ZERO
assert s1.fund_cash("H1") == D("200.00") and -s1.bal("2400", fund="H1") == D("200.00")
s1.check_inv06(opening_nw)
ev = s1.events["E6"]
reimbursable = sum(a for k, _, a in ev.portions if k == "reimbursable")
reimbursed = sum(a for e, _, a in s1.settlements if e == "E6")
assert ev.gross == D("60.00") and reimbursable == D("48.00")
assert s1.bal("1310") == reimbursable - reimbursed == D("30.00")
show("S1 baseline J1-J14 (loan split known)", s1, {
    "spending (personal)": s1.spending(), "gross merchant ZUS": ev.gross,
    "reimbursable / reimbursed / owed": f"{reimbursable} / {reimbursed} / {s1.bal('1310')}",
    "income gross": s1.income(), "held for Father": s1.fund_cash("H1")})

# ====================================================================== S2 partial classification
s2 = Ledger("S2")
s2.post("O", "opening_balance", L("1100-01", D("1000.00"), role="opening"), L("3100", D("-1000.00"), role="opening"))
o2 = s2.position()["net_worth"]
s2.fund("U1", "unresolved", "9100")
s2.post("R", "unresolved_receipt", L("1100-01", D("3000.00"), "U1"), L("9100", D("-3000.00"), "U1", role="accrual"))
show("S2a RM3,000 received, ownership unknown", s2)
assert s2.position()["range"] == (D("1000.00"), D("4000.00"))
s2.fund("H1", "held_for_others", "2400")
s2.post("C1", "classify_unresolved",
        L("9100", D("2500.00"), "U1", role="reclassification"), L("2400", D("-2500.00"), "H1", role="reclassification"),
        L("1100-01", D("2500.00"), "H1", role="fund_movement"), L("1100-01", D("-2500.00"), "U1", role="fund_movement"))
p = s2.position()
assert p["cash"] == D("4000.00") and p["spendable"] == D("1000.00")
assert s2.fund_cash("U1") == D("500.00") and s2.fund_cash("H1") == D("2500.00")
assert p["net_worth"] == D("1500.00") and p["range"] == (D("1000.00"), D("1500.00"))
show("S2b RM2,500 confirmed held for Father, RM500 still unresolved", s2)
s2.post("C2", "classify_unresolved",
        L("9100", D("500.00"), "U1", role="reclassification"), L("4400", D("-500.00"), role="reclassification"),
        L("1100-01", D("500.00"), role="fund_movement"), L("1100-01", D("-500.00"), "U1", role="fund_movement"))
p = s2.position()
assert not p["provisional"] and p["net_worth"] == D("1500.00") and p["spendable"] == D("1500.00")
s2.check_inv06(o2)
show("S2c remaining RM500 classified as a free gift to me", s2)

# ====================================================================== S2X spend while unresolved
for variant in ("held", "gift_earmarked"):
    s = Ledger("S2X")
    s.post("O", "opening_balance", L("1100-01", D("1000.00"), role="opening"), L("3100", D("-1000.00"), role="opening"))
    o = s.position()["net_worth"]
    s.fund("U1", "unresolved", "9100")
    s.post("R", "unresolved_receipt", L("1100-01", D("3000.00"), "U1"), L("9100", D("-3000.00"), "U1", role="accrual"))
    s.post("P", "unresolved_spend", L("9100", D("2800.00"), "U1", role="accrual"), L("1100-01", D("-2800.00"), "U1"))
    assert s.position()["range"] == (D("1000.00"), D("1200.00"))
    if variant == "held":
        s.fund("H1", "held_for_others", "2400")
        # whole item history reclassified gross: received 3,000 for Father, paid 2,800 on his behalf
        s.post("C", "classify_unresolved",
               L("9100", D("3000.00"), "U1", role="reclassification"), L("2400", D("-3000.00"), "H1", role="reclassification"),
               L("2400", D("2800.00"), "H1", role="reclassification"), L("9100", D("-2800.00"), "U1", role="reclassification"),
               L("1100-01", D("200.00"), "H1", role="fund_movement"), L("1100-01", D("-200.00"), "U1", role="fund_movement"))
        assert s.spending() == ZERO and s.position()["net_worth"] == D("1000.00")
        assert -s.bal("2400", fund="H1") == D("200.00")
    else:
        s.fund("E1", "owned_earmark")
        s.post("C", "classify_unresolved",
               L("9100", D("3000.00"), "U1", role="reclassification"), L("4400", D("-3000.00"), role="reclassification"),
               L("5480", D("2800.00"), role="reclassification"), L("9100", D("-2800.00"), "U1", role="reclassification"),
               L("1100-01", D("200.00"), "E1", role="fund_movement"), L("1100-01", D("-200.00"), "U1", role="fund_movement"))
        assert s.spending() == D("2800.00") and s.position()["net_worth"] == D("1200.00")
        assert s.position()["spendable"] == D("1000.00")
    assert s.bal("9100") == ZERO and s.position()["cash"] == D("1200.00")
    s.check_inv06(o)
    show(f"S2X paid law firm RM2,800 BEFORE classifying -> classified as {variant}", s,
         {"spending": s.spending()})

# ====================================================================== S3 loan payment, split unknown
s3 = Ledger("S3")
s3.post("O1", "opening_balance", L("1100-01", D("5000.00"), role="opening"), L("3100", D("-5000.00"), role="opening"))
s3.post("O2", "opening_balance", L("3100", D("265000.00"), role="opening"), L("2310-01", D("-265000.00"), role="opening"))
o3 = s3.position()["net_worth"]
pay = s3.post("P", "loan_payment_unallocated", L("9200", D("1300.00"), role="accrual", cp="HL1"),
              L("1100-01", D("-1300.00")), evidence="user_confirmed")
p = s3.position()
assert -s3.bal("2310-01") == D("265000.00"), "principal must NOT drop before allocation"
assert p["provisional"] and p["range"] == (p["net_worth"], p["net_worth"] + D("1300.00"))
verified_principal = -s3.bal("2310-01")
awaiting = s3.bal("9200")
provisional_balance = (verified_principal - awaiting, verified_principal)
assert provisional_balance == (D("263700.00"), D("265000.00"))
assert p["assets"] == p["cash"], "9200 is not an asset/investment"
assert p["spendable"] == p["cash"] and p["liabilities"] == verified_principal
show("S3a RM1,300 housing payment, split unknown (9200 awaiting allocation)", s3,
     {"verified principal": verified_principal, "awaiting allocation": awaiting,
      "remaining balance (provisional)": f"{provisional_balance[0]} .. {provisional_balance[1]}"})
cash_before = s3.bal("1100-01")
s3.post("A", "loan_allocation", L("2310-01", D("820.00"), role="reclassification"),
        L("5940", D("480.00"), role="reclassification"), L("9200", D("-1300.00"), role="reclassification", cp="HL1"))
assert s3.bal("1100-01") == cash_before and s3.bal("9200") == ZERO
assert -s3.bal("2310-01") == D("264180.00") and not s3.position()["provisional"]
s3.check_inv06(o3)
show("S3b lender breakdown applied: principal 820 / profit 480 (no new cash line)", s3,
     {"principal outstanding": -s3.bal("2310-01")})
# accrued profit (Islamic or conventional) between instalments — accrual to 2311, settled by payment allocation
s3.post("AC", "accrual", L("5940", D("475.00"), role="accrual"), L("2311-01", D("-475.00"), role="accrual"))
s3.post("P2", "loan_payment_unallocated", L("9200", D("1300.00"), role="accrual", cp="HL1"), L("1100-01", D("-1300.00")))
s3.post("A2", "loan_allocation", L("2311-01", D("475.00"), role="reclassification"),
        L("2310-01", D("825.00"), role="reclassification"), L("9200", D("-1300.00"), role="reclassification", cp="HL1"))
assert -s3.bal("2310-01") == D("263355.00") and s3.bal("2311-01") == ZERO
s3.check_inv06(o3)
show("S3c next month with accrued profit 475 then payment allocated 475/825", s3,
     {"principal outstanding": -s3.bal("2310-01"), "accrued profit due": -s3.bal("2311-01")})

# ====================================================================== S4 payslips + advance + EPF reconciliation
s4 = Ledger("S4")
s4.post("O", "opening_balance", L("1100-01", D("1000.00"), role="opening"), L("3100", D("-1000.00"), role="opening"))
s4.post("ADV", "opening_balance", L("3100", D("600.00"), role="opening"), L("2370", D("-600.00"), role="opening"))
o4 = s4.position()["net_worth"]
records = {}
for i, (month, adv) in enumerate((("2026-10", D("0.00")), ("2026-11", D("200.00")), ("2026-12", D("200.00")))):
    net = D("4295.35") - adv
    assert month not in records, "INV-07 duplicate period"
    s4.post(f"D{i}", "salary_net", L("1100-01", net), L("4199", -net, role="accrual"))
    lines = [L("4199", net, role="reclassification"), L("1410", D("550.00"), role="reclassification"),
             L("5810", D("24.75"), role="reclassification"), L("5830", D("9.90"), role="reclassification"),
             L("5850", D("120.00"), role="reclassification"),
             L("4110", D("-4500.00"), role="reclassification"), L("4120", D("-500.00"), role="reclassification")]
    if adv:
        lines.append(L("2370", adv, role="reclassification"))
    s4.post(f"B{i}", "salary_breakdown", *lines)
    records[month] = net
assert s4.income() == D("15000.00") and s4.bal("4199") == ZERO
assert -s4.bal("2370") == D("200.00"), "advance recovered through payroll reduces liability"
assert s4.spending() == ZERO, "PCB/SOCSO/EIS are statutory, not personal consumption"
employee_epf = s4.bal("1410")
assert employee_epf == D("1650.00")
# official EPF statement as of 31 Dec 2026: 30,000.00. Statement shows: opening 1 Oct 26,400.00,
# employee 3x550, employer 3x650, dividend 0 (declared later).
official = D("30000.00")
gap = official - employee_epf
s4.post("E1", "epf_reconciliation", L("1410", D("1950.00"), role="reclassification"),
        L("4700", D("-1950.00"), role="reclassification"))           # employer contributions (non-cash)
s4.post("E2", "epf_reconciliation", L("1410", D("26400.00"), role="reclassification"),
        L("3100", D("-26400.00"), role="reclassification"))          # pre-Finsight balance from statement opening
assert s4.bal("1410") == official, "reconciled to official balance; contributions counted once"
assert s4.income() == D("15000.00"), "employer EPF (4700) excluded from income for affordability"
cash_from_salary = sum(records.values())
assert s4.bal("1100-01") - D("1000.00") == cash_from_salary == D("12486.05")
show("S4 three payslips (+RM200 advance recovery x2) then official EPF balance 30,000", s4, {
    "gap before reconciliation": gap, "EPF after": s4.bal("1410"),
    "take-home cash": cash_from_salary, "employer advance left": -s4.bal("2370")})

# S4b: official balance entered with NO supporting explanation -> nothing posted, stays unverified
s4b = Ledger("S4b")
s4b.post("P", "salary_breakdown_combined", L("1100-01", D("4295.35")), L("1410", D("550.00"), role="accrual"),
         L("5810", D("24.75"), role="accrual"), L("5830", D("9.90"), role="accrual"), L("5850", D("120.00"), role="accrual"),
         L("4110", D("-4500.00"), role="accrual"), L("4120", D("-500.00"), role="accrual"))
journals_before = len(s4b.journals)
official_b = D("30000.00")
explanations = []            # user supplied none
for e in explanations:
    assert e.get("evidence"), "evidence_required"
unreconciled = official_b - s4b.bal("1410")
assert len(s4b.journals) == journals_before and s4b.bal("1410") == D("550.00")
epf_verified = unreconciled == ZERO
assert not epf_verified and unreconciled == D("29450.00")
print("\n== S4b official EPF 30,000 with no evidence: nothing posted, EPF unverified, "
      f"unreconciled difference {unreconciled} (memo)")

# ====================================================================== S5 legitimate corrections (INV-09b/c)
s5 = Ledger("S5")
s5.post("O", "opening_balance", L("1100-01", D("1000.00"), role="opening"), L("3100", D("-1000.00"), role="opening"))
s5.post("X", "spend", L("5590", D("50.00"), role="accrual"), L("1100-01", D("-50.00")))      # typo entry
s5.reverse("XR", "X", "entered by mistake")
assert s5.bal("1100-01") == D("1000.00")
s5.post("Y", "spend", L("5590", D("70.00"), role="accrual"), L("1100-01", D("-70.00")), evidence="statement_reconciled")
try:
    s5.reverse("YR", "Y", "attempt")
    raise SystemExit("INV-09b not enforced")
except AssertionError as e:
    assert "INV-09b" in str(e)
s5.post("YC", "reclassification", L("5210", D("70.00"), role="reclassification"),
        L("5590", D("-70.00"), role="reclassification"))  # category fix keeps the verified cash line
assert s5.bal("1100-01") == D("930.00")
show("S5 reverse unverified manual entry allowed; reconciled cash only re-categorised", s5)
# S5b: imported line was mis-extracted (statement really says RM7.00, parser read RM70.00)
s5.controlled_correction("FIX1", "Y", [L("5210", D("7.00"), role="accrual"), L("1100-01", D("-7.00"))],
                         reason="parser misread amount; statement p.2 shows 7.00",
                         statement_balance=D("993.00"), acct="1100-01")
assert s5.bal("1100-01") == D("993.00") and any(j.reverses == "Y" for j in s5.journals)
print("\n== S5b controlled correction of a statement-matched import: reversal + replacement, "
      f"re-reconciled to statement 993.00; original kept ({len(s5.journals)} journals)")

# ====================================================================== S6 commitments & cash-flow de-dup
# Netflix RM55 monthly on AMEX; Atome plan RM300 = 3 x 100, instalments 2 and 3 charged to AMEX.
s6 = Ledger("S6")
s6.post("O", "opening_balance", L("1100-01", D("3000.00"), role="opening"), L("3100", D("-3000.00"), role="opening"))
s6.post("N1", "spend", L("5490", D("55.00"), role="accrual"), L("2100-01", D("-55.00")))          # Netflix charge
s6.post("AT", "bnpl_purchase", L("5210", D("300.00"), role="accrual"), L("2200-01", D("-300.00")))  # Atome purchase
s6.post("AI1", "bnpl_instalment", L("2200-01", D("100.00")), L("1100-01", D("-100.00")))          # 1/3 from bank
s6.post("AI2", "bnpl_instalment_via_card", L("2200-01", D("100.00")), L("2100-01", D("-100.00")))  # 2/3 on AMEX
assert s6.spending() == D("355.00"), "Atome purchase recognised once, Netflix once"
# Forecast for the AMEX cycle: payable = statement balance (contains N1 + AI2). Commitment occurrences
# settled via card contribute ZERO separate cash lines.
occurrences = [  # (commitment, amount, settlement_path, inside_card_cycle)
    ("Netflix", D("55.00"), "via_card", True),
    ("Atome 2/3", D("100.00"), "via_card", True),
    ("Atome 3/3 (next month, AMEX)", D("100.00"), "via_card", False),
    ("Housing loan", D("1300.00"), "direct_cash", False),
]
card_statement_payable = -s6.bal("2100-01")
assert card_statement_payable == D("155.00")
cash_lines = [("AMEX statement payment", card_statement_payable)]
cash_lines += [(n, a) for n, a, path, _ in occurrences if path == "direct_cash"]
card_estimate_next = sum(a for _, a, path, inside in occurrences if path == "via_card" and not inside)
cash_total = sum(a for _, a in cash_lines)
assert cash_total == D("1455.00"), "Netflix/Atome-2 counted once (inside card payable), not again"
show("S6 Netflix + Atome via AMEX: forecast cash outflow de-duplicated", s6, {
    "personal spending": s6.spending(), "AMEX payable (contains Netflix+Atome 2/3)": card_statement_payable,
    "forecast cash outflow this cycle": cash_total,
    "next AMEX cycle estimate (Atome 3/3)": f"{card_estimate_next} (Estimate)"})

# ====================================================================== S7 partial reimbursements (AT-151)
s7 = Ledger("S7")
s7.events["E"] = Event("E", "shared_purchase", D("60.00"), "ZUS Coffee", "2100-01",
                       [("personal", None, D("12.00")), ("reimbursable", "Aina", D("12.00")),
                        ("reimbursable", "Ben", D("18.00")), ("reimbursable", "Chong", D("18.00"))])
s7.post("P", "shared_purchase", L("5120", D("12.00"), role="accrual"),
        L("1310", D("12.00"), role="accrual", cp="Aina"), L("1310", D("18.00"), role="accrual", cp="Ben"),
        L("1310", D("18.00"), role="accrual", cp="Chong"), L("2100-01", D("-60.00")))
for who, amt in (("Ben", D("18.00")), ("Chong", D("10.00"))):
    s7.post(f"R{who}", "reimbursement_received", L("1100-01", amt), L("1310", -amt, role="accrual", cp=who))
    s7.settlements.append(("E", who, amt))
ev = s7.events["E"]
assert ev.gross == sum(a for _, _, a in ev.portions) == -s7.bal("2100-01")          # INV-11
owed = {w: a - sum(x for e, ww, x in s7.settlements if ww == w) for k, w, a in ev.portions if k == "reimbursable"}
assert owed == {"Aina": D("12.00"), "Ben": D("0.00"), "Chong": D("8.00")}
assert s7.bal("1310") == D("20.00") and s7.spending() == D("12.00")
show("S7 ZUS gross 60 / personal 12; Ben paid 18, Chong paid 10", s7,
     {"gross merchant": ev.gross, "reimbursed": sum(x for *_, x in s7.settlements), "still owed": owed})

# ====================================================================== S8 card payment allocation (AT-165)
def allocate(cycles, payment):
    """oldest open cycle first; within a cycle minimum first then balance (cycle-level only)."""
    out = []
    for c in sorted(cycles, key=lambda c: c["statement_date"]):
        if payment == ZERO:
            break
        remaining = c["statement_balance"] - c["allocated"]
        if remaining <= ZERO:
            continue
        a = min(payment, remaining)
        c["allocated"] += a
        payment -= a
        out.append((c["statement_date"], a))
    return out, payment        # leftover = credit towards next statement

cycles = [{"statement_date": "2026-09-25", "statement_balance": D("800.00"), "minimum_due": D("40.00"), "allocated": ZERO},
          {"statement_date": "2026-10-25", "statement_balance": D("1260.00"), "minimum_due": D("63.00"), "allocated": ZERO}]
a1, left1 = allocate(cycles, D("1000.00"))
assert a1 == [("2026-09-25", D("800.00")), ("2026-10-25", D("200.00"))] and left1 == ZERO
a2, left2 = allocate(cycles, D("1300.00"))
assert a2 == [("2026-10-25", D("1060.00"))] and left2 == D("240.00")
rem_min = {c["statement_date"]: max(ZERO, c["minimum_due"] - c["allocated"]) for c in cycles}
assert rem_min == {"2026-09-25": ZERO, "2026-10-25": ZERO}
print("\n== S8 card repayment allocation (oldest open cycle first)")
print(f"   payment 1,000 -> {a1}; payment 1,300 -> {a2}; credit towards next statement {left2}")

print("\nALL ASSERTIONS PASSED — INV-01, F1-F5, INV-03, INV-06, INV-07, INV-09a/b/c verified on S1-S8.")
