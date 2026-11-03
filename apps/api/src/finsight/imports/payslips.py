"""Payslip extraction: schema, label mapping, a synthetic reference payslip layout, and payroll validation
(FR-INC-03..10). Like statements, real employer layouts are added as plugins when redacted samples arrive."""

import re
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from finsight.imports.parsers.base import Detection, ParseError, is_amount, money, parse_date, signature
from finsight.imports.schema import ParsedDoc
from finsight.imports.validation import Check

ZERO = Decimal("0.00")

# Deterministic label → type mapping (English + Malay). Unknown labels stay unmapped → owner decides (FR-IMP-06).
EARNING_LABELS = [
    (r"\b(BASIC|GAJI POKOK|BASIC SALARY)\b", "basic"),
    (r"\b(FIXED ALLOWANCE|ELAUN TETAP|HOUSING ALLOWANCE|TRANSPORT ALLOWANCE)\b", "fixed_allowance"),
    (r"\b(ALLOWANCE|ELAUN)\b", "variable_allowance"),
    (r"\b(OVERTIME|OT|LEBIH MASA)\b", "overtime"),
    (r"\b(BONUS)\b", "bonus"),
    (r"\b(COMMISSION|KOMISEN)\b", "commission"),
    (r"\b(ARREARS|TUNGGAKAN)\b", "arrears"),
]
DEDUCTION_LABELS = [
    (r"\b(EPF|KWSP)\b", "employee_epf"),
    (r"\b(LINDUNG 24 JAM|SKBBK)\b", "skbbk"),
    (r"\b(SOCSO|PERKESO|SKSPS)\b", "socso"),
    (r"\b(EIS|SIP)\b", "eis"),
    (r"\b(PCB|MTD|INCOME TAX|CUKAI)\b", "pcb"),
    (r"\b(ZAKAT)\b", "zakat"),
    (r"\b(ADVANCE|PENDAHULUAN)\b", "advance_recovery"),
]
EMPLOYER_LABELS = [
    (r"\b(EPF|KWSP)\b", "employer_epf"),
    (r"\b(SOCSO|PERKESO)\b", "employer_socso"),
    (r"\b(EIS|SIP)\b", "employer_eis"),
]


def map_label(label: str, side: str) -> str | None:
    table = {
        "earning": EARNING_LABELS,
        "employee_deduction": DEDUCTION_LABELS,
        "employer_contribution": EMPLOYER_LABELS,
    }[side]
    up = label.upper()
    return next((t for rx, t in table if re.search(rx, up)), None)


class PayslipItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    side: str  # earning | employee_deduction | employer_contribution
    label: str
    type: str | None = None
    amount: Decimal = Field(ge=0)
    page: int | None = None
    bbox: list[float] | None = None
    raw_text: str | None = None


class ExtractedPayslip(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employer: str | None = None
    period_start: date | None = None
    period_end: date | None = None
    pay_date: date | None = None
    items: list[PayslipItem] = Field(default_factory=list)
    stated_gross: Decimal | None = None
    stated_total_deductions: Decimal | None = None
    stated_net: Decimal | None = None
    ytd: dict[str, Decimal] = Field(default_factory=dict)  # e.g. {"gross": .., "employee_epf": .., "pcb": ..}


def validate_payslip(p: ExtractedPayslip, previous_ytd: dict[str, Decimal] | None = None) -> list[Check]:
    """FR-INC-10 payroll validation. Checks run only for figures the payslip prints."""
    earn = sum((i.amount for i in p.items if i.side == "earning"), ZERO)
    ded = sum((i.amount for i in p.items if i.side == "employee_deduction"), ZERO)
    out: list[Check] = []
    if p.stated_gross is None:
        out.append(Check("gross", "n/a", "Gross pay not printed."))
    else:
        out.append(
            Check(
                "gross",
                "pass" if earn == p.stated_gross else "fail",
                f"Earnings add up to {earn:.2f}; payslip says {p.stated_gross:.2f}.",
                f"{p.stated_gross:.2f}",
                f"{earn:.2f}",
            )
        )
    if p.stated_total_deductions is None:
        out.append(Check("total_deductions", "n/a", "Total deductions not printed."))
    else:
        out.append(
            Check(
                "total_deductions",
                "pass" if ded == p.stated_total_deductions else "fail",
                f"Deductions add up to {ded:.2f}; payslip says {p.stated_total_deductions:.2f}.",
                f"{p.stated_total_deductions:.2f}",
                f"{ded:.2f}",
            )
        )
    if p.stated_net is None:
        out.append(Check("net", "fail", "Net pay not read — it is always printed on a payslip."))
    else:
        out.append(
            Check(
                "net",
                "pass" if earn - ded == p.stated_net else "fail",
                f"Gross − deductions = {earn - ded:.2f}; payslip says net {p.stated_net:.2f}.",
                f"{p.stated_net:.2f}",
                f"{earn - ded:.2f}",
            )
        )
    unmapped = [i.label for i in p.items if i.type is None]
    out.append(
        Check(
            "labels_mapped",
            "fail" if unmapped else "pass",
            f"Choose what these lines are: {', '.join(unmapped)}." if unmapped else "Every line is recognised.",
        )
    )
    if not previous_ytd or not p.ytd:
        out.append(Check("ytd_continuity", "n/a", "No earlier payslip year-to-date figures to compare with."))
    else:
        bad = []
        current = {
            "gross": earn,
            **{
                t: sum((i.amount for i in p.items if i.type == t), ZERO)
                for t in ("employee_epf", "pcb", "socso", "eis")
            },
        }
        for k, ytd in p.ytd.items():
            if k in previous_ytd and k in current and previous_ytd[k] + current[k] != ytd:
                bad.append(f"{k}: {previous_ytd[k]:.2f} + {current[k]:.2f} ≠ {ytd:.2f}")
        out.append(
            Check(
                "ytd_continuity",
                "fail" if bad else "pass",
                "Year-to-date doesn't follow on: " + "; ".join(bad) if bad else "Year-to-date follows on.",
            )
        )
    return out


# ------------------------------------------------------------------ synthetic reference payslip layout
SECTIONS = {
    "EARNINGS": "earning",
    "DEDUCTIONS": "employee_deduction",
    "EMPLOYER CONTRIBUTIONS": "employer_contribution",
}
_FMT = ("%d/%m/%Y",)


class ReferencePayslipParser:
    """'PAYSLIP (SYNTHETIC)' — proves the payslip path (T1/T2). Not a real employer layout (supported=False)."""

    id = "reference.payslip.v1"
    version = "1"
    institution_code = None
    statement_type = "payslip"
    supported = False
    known_signatures = {signature(["PAYSLIP (SYNTHETIC)", "EARNINGS", "DEDUCTIONS", "NET PAY"])}

    def _markers(self, doc: ParsedDoc) -> list[str]:
        text = doc.full_text().upper()
        return [m for m in ("PAYSLIP (SYNTHETIC)", "EARNINGS", "DEDUCTIONS", "NET PAY") if m in text]

    def detect(self, doc: ParsedDoc) -> Detection | None:
        if doc.source == "csv" or not doc.pages:
            return None
        markers = self._markers(doc)
        if "PAYSLIP (SYNTHETIC)" not in markers:
            return None
        return Detection(score=len(markers) / 4, signature=signature(markers), markers=markers)

    def parse(self, doc: ParsedDoc) -> ExtractedPayslip:
        text = "\n".join(p.text() for p in doc.pages)

        def after(label: str):
            m = re.search(re.escape(label) + r"\s*:?\s*([^\n]+)", text, re.IGNORECASE)
            return m.group(1).strip() if m else None

        def amount_after(label: str):
            v = after(label)
            tok = v.split()[0] if v else ""
            return money(tok) if tok and is_amount(tok) else None

        period = re.search(r"(\d{2}/\d{2}/\d{4})\s*-\s*(\d{2}/\d{2}/\d{4})", text)
        pd = after("Pay Date")
        p = ExtractedPayslip(
            employer=after("Employer"),
            period_start=parse_date(period.group(1), _FMT) if period else None,
            period_end=parse_date(period.group(2), _FMT) if period else None,
            pay_date=parse_date(pd.split()[0], _FMT) if pd else None,
            stated_gross=amount_after("Gross Pay"),
            stated_total_deductions=amount_after("Total Deductions"),
            stated_net=amount_after("Net Pay"),
        )
        for key, label in (("gross", "YTD Gross"), ("employee_epf", "YTD EPF"), ("pcb", "YTD PCB")):
            if (v := amount_after(label)) is not None:
                p.ytd[key] = v
        side = None
        for page in doc.pages:
            for row in page.lines():
                words = [w.text for w in row]
                line = " ".join(words).upper()
                if line in SECTIONS or line.rstrip(" AMOUNT").strip() in SECTIONS:
                    side = SECTIONS.get(line) or SECTIONS[line.rstrip(" AMOUNT").strip()]
                    continue
                if line.startswith(("GROSS PAY", "TOTAL DEDUCTIONS", "NET PAY", "YTD")):
                    side = None
                    continue
                if side and len(words) >= 2 and is_amount(words[-1]):
                    label = " ".join(words[:-1])
                    p.items.append(
                        PayslipItem(
                            side=side,
                            label=label,
                            type=map_label(label, side),
                            amount=money(words[-1]),
                            page=page.number,
                            raw_text=" ".join(words),
                            bbox=[
                                min(w.x0 for w in row),
                                min(w.top for w in row),
                                max(w.x1 for w in row),
                                max(w.bottom for w in row),
                            ],
                        )
                    )
        if not p.items:
            raise ParseError("no payslip lines found")
        return p


# ------------------------------------------------------------------ real layout: two-column "MTD / YTD" payslip
_MONTHS = {m: i for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}
_MONTH_YEAR = re.compile(r"\b(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*\s+(\d{4})\b")
_DMY = re.compile(r"^\d{2}/\d{2}/\d{4}$")
_RIGHT_SECTIONS = {
    "E.P.F": "epf",
    "EPF": "epf",
    "KWSP": "epf",
    "K.W.S.P": "epf",
    "SOCSO": "socso",
    "PERKESO": "socso",
    "E.I.S": "eis",
    "EIS": "eis",
    "SIP": "eis",
    "TAX": "pcb",
    "PCB": "pcb",
}


class MtdYtdPayslipParser:
    """Employer payslip with earnings / deductions on the left and an "MTD / YTD" block (EPF, SOCSO, EIS, Tax —
    employee and employer rows) on the right. Built from the owner's redacted sample (2026-11-03). Every figure is
    read as printed; employer contributions are recorded as such (never cash). supported=False until owner-verified."""

    id = "payslip.mtdytd.v1"
    version = "1"
    institution_code = None
    statement_type = "payslip"
    supported = False
    MARKERS = ("PAYSLIP", "GROSS PAY", "TOTAL DEDUCTION", "NET PAY", "MTD|YTD")
    known_signatures = {signature(list(MARKERS))}
    SPLIT_X = 390  # left: earnings & deductions; right: MTD / YTD statutory block

    def _markers(self, doc: ParsedDoc) -> list[str]:
        if doc.source == "csv" or not doc.pages:
            return []
        text = doc.full_text().upper()
        if "PAYSLIP (SYNTHETIC)" in text:
            return []
        out = [m for m in self.MARKERS[:4] if m in text]
        if any({"MTD", "YTD"} <= {w.text.upper() for w in r} for p in doc.pages for r in p.lines()):
            out.append(self.MARKERS[4])
        return out

    def detect(self, doc: ParsedDoc) -> Detection | None:
        m = self._markers(doc)
        if "PAYSLIP" not in m or "NET PAY" not in m or "MTD|YTD" not in m:
            return None
        return Detection(score=len(m) / len(self.MARKERS), signature=signature(m), markers=m)

    @staticmethod
    def _amounts(words) -> list:
        return [w for w in words if is_amount(w.text)]

    def parse(self, doc: ParsedDoc) -> ExtractedPayslip:
        import calendar

        p = ExtractedPayslip()
        zone, right_sec = "earnings", None
        right: dict[tuple[str, str], tuple[Decimal, Decimal | None]] = {}
        pcb_line = None
        for page in doc.pages:
            for row in page.lines():
                up = " ".join(w.text for w in row).upper()
                if p.employer is None and "PAYSLIP" in up:
                    words = [w.text for w in row]
                    p.employer = " ".join(words[: [x.upper() for x in words].index("PAYSLIP")]) or None
                    dates = [w.text for w in row if _DMY.match(w.text)]
                    if dates:
                        p.pay_date = parse_date(dates[-1], _FMT)
                    continue
                if p.period_start is None and (m := _MONTH_YEAR.search(up)):
                    y, mo = int(m.group(2)), _MONTHS[m.group(1)]
                    p.period_start, p.period_end = date(y, mo, 1), date(y, mo, calendar.monthrange(y, mo)[1])
                left = [w for w in row if w.x0 < self.SPLIT_X]
                rgt = [w for w in row if w.x0 >= self.SPLIT_X]
                if rgt:
                    head = rgt[0].text.upper().rstrip(":")
                    if len(rgt) == 1 and head in _RIGHT_SECTIONS:
                        right_sec = _RIGHT_SECTIONS[head]
                    elif right_sec and head in ("EMPLOYEE", "EMPLOYER"):
                        a = self._amounts(rgt)
                        if a:
                            right[(right_sec, head.lower())] = (
                                money(a[0].text),
                                money(a[1].text) if len(a) > 1 else None,
                            )
                if not left:
                    continue
                lup = " ".join(w.text for w in left).upper()
                amts = self._amounts(left)
                if lup.startswith("GROSS PAY"):
                    p.stated_gross = money(amts[-1].text) if amts else None
                    zone = "deductions"
                    continue
                if lup.startswith("TOTAL DEDUCTION"):
                    p.stated_total_deductions = money(amts[-1].text) if amts else None
                    zone = "after"
                    continue
                if lup.startswith("NET PAY"):
                    p.stated_net = money(amts[-1].text) if amts else None
                    continue
                if lup.startswith("PCB"):
                    pcb_line = money(amts[-1].text) if amts else None
                    continue
                if not amts or zone == "after" or p.employer is None:
                    continue
                label = " ".join(w.text for w in left if not is_amount(w.text) and w.text.upper() != "RM").strip()
                if not label or label.upper().startswith(("EMPLOYEE NO", "PAYMENT")):
                    continue
                side = "earning" if zone == "earnings" else "employee_deduction"
                p.items.append(
                    PayslipItem(
                        side=side,
                        label=label,
                        type=map_label(label, side),
                        amount=money(amts[-1].text),
                        page=page.number,
                        raw_text=" ".join(w.text for w in left),
                        bbox=[
                            min(w.x0 for w in left),
                            min(w.top for w in left),
                            max(w.x1 for w in left),
                            max(w.bottom for w in left),
                        ],
                    )
                )
        if not p.items or p.stated_net is None:
            raise ParseError("payslip lines not found")
        # PCB: deducted only if the printed total says so (the left list may omit it). Never assumed.
        tax_mtd = (right.get(("pcb", "employee")) or (pcb_line, None))[0]
        listed = sum((i.amount for i in p.items if i.side == "employee_deduction"), ZERO)
        if tax_mtd and not any(i.type == "pcb" for i in p.items) and p.stated_total_deductions is not None:
            if listed + tax_mtd == p.stated_total_deductions:
                p.items.append(
                    PayslipItem(
                        side="employee_deduction",
                        label="PCB (tax, MTD)",
                        type="pcb",
                        amount=tax_mtd,
                        raw_text="Tax EMPLOYEE (MTD)",
                    )
                )
        for sec, label in (("epf", "Employer EPF"), ("socso", "Employer SOCSO"), ("eis", "Employer EIS")):
            mtd = right.get((sec, "employer"), (None,))[0]
            if mtd:
                p.items.append(
                    PayslipItem(
                        side="employer_contribution",
                        label=label,
                        type=map_label(label, "employer_contribution"),
                        amount=mtd,
                        raw_text=f"{sec.upper()} EMPLOYER (MTD)",
                    )
                )
        for sec, key in (("epf", "employee_epf"), ("socso", "socso"), ("eis", "eis"), ("pcb", "pcb")):
            ytd = right.get((sec, "employee"), (None, None))[1]
            if ytd is not None:
                p.ytd[key] = ytd
        return p


# ------------------------------------------------------------------ staging, review, posting
def _now():
    from datetime import UTC, datetime

    return datetime.now(UTC)


def _norm(s: str | None) -> str:
    return re.sub(r"[^A-Z0-9]+", " ", (s or "").upper().replace("(SYNTHETIC)", "")).strip()


def _source_for(db, employer: str | None):
    """Match the payslip's employer to one income source (by employer name or source name). Never guessed."""
    from sqlalchemy import select

    from finsight.accounts.models import Counterparty
    from finsight.income.models import IncomeSource

    want = _norm(employer)
    if not want:
        return None
    hits = []
    for src in db.scalars(select(IncomeSource).where(IncomeSource.archived.is_(False))):
        names = {_norm(src.name)}
        if src.employer_counterparty_id:
            names.add(_norm(db.get(Counterparty, src.employer_counterparty_id).name))
        if any(n and (n in want or want in n) for n in names):
            hits.append(src)
    return hits[0] if len(hits) == 1 else None


def stage(db, doc, p: ExtractedPayslip, tier: str):
    from finsight.imports.models import PayslipImport, PayslipImportItem

    src = _source_for(db, p.employer)
    ps = PayslipImport(
        document_id=doc.id,
        income_source_id=src.id if src else None,
        employer=p.employer,
        period_start=p.period_start,
        period_end=p.period_end,
        pay_date=p.pay_date,
        stated_gross=p.stated_gross,
        stated_total_deductions=p.stated_total_deductions,
        stated_net=p.stated_net,
        ytd={k: str(v) for k, v in p.ytd.items()},
        tier=tier,
    )
    db.add(ps)
    db.flush()
    for i, it in enumerate(p.items, 1):
        db.add(
            PayslipImportItem(
                payslip_id=ps.id,
                line_no=i,
                side=it.side,
                label=it.label,
                type=it.type,
                amount=it.amount,
                page=it.page,
                bbox=it.bbox,
                raw_text=it.raw_text,
                extracted=it.model_dump(mode="json"),
            )
        )
    db.flush()
    return refresh(db, ps)


def items_of(db, ps):
    from sqlalchemy import select

    from finsight.imports.models import PayslipImportItem

    return list(
        db.scalars(
            select(PayslipImportItem).where(PayslipImportItem.payslip_id == ps.id).order_by(PayslipImportItem.line_no)
        )
    )


def as_extracted(db, ps) -> ExtractedPayslip:
    return ExtractedPayslip(
        employer=ps.employer,
        period_start=ps.period_start,
        period_end=ps.period_end,
        pay_date=ps.pay_date,
        stated_gross=ps.stated_gross,
        stated_total_deductions=ps.stated_total_deductions,
        stated_net=ps.stated_net,
        ytd={k: Decimal(v) for k, v in (ps.ytd or {}).items()},
        items=[PayslipItem(side=i.side, label=i.label, type=i.type, amount=i.amount) for i in items_of(db, ps)],
    )


def _previous_ytd(db, ps) -> dict[str, Decimal] | None:
    """YTD continuity (FR-INC-10) against the previous payslip of the same source in the same calendar year."""
    from sqlalchemy import select

    from finsight.imports.models import PayslipImport

    if not ps.income_source_id or not ps.period_start:
        return None
    prev = db.scalar(
        select(PayslipImport)
        .where(
            PayslipImport.income_source_id == ps.income_source_id,
            PayslipImport.id != ps.id,
            PayslipImport.status != "rejected",
            PayslipImport.period_end < ps.period_start,
        )
        .order_by(PayslipImport.period_end.desc())
        .limit(1)
    )
    if prev is None or prev.period_end.year != ps.period_start.year or not prev.ytd:
        return None
    return {k: Decimal(v) for k, v in prev.ytd.items()}


def refresh(db, ps):
    from finsight.imports.validation import readiness, report

    checks = validate_payslip(as_extracted(db, ps), _previous_ytd(db, ps))
    if ps.income_source_id is None:
        checks.append(Check("income_source", "fail", "Choose which income source (employer) this payslip is for."))
    if ps.period_start is None or ps.period_end is None:
        checks.append(Check("pay_period", "fail", "The pay period wasn't read; enter it."))
    checks += statutory_checks(db, ps)
    ps.validation = report(checks)
    ps.readiness = "failed" if readiness(checks) == "failed" else "ready"  # a payslip always prints its net
    db.flush()
    return ps


STATUS_MAP = {"ok": "pass", "check_with_hr": "warn", "not_checked": "n/a"}


def statutory_checks(db, ps) -> list[Check]:
    """FR-INC-11 (warn-only): payslip statutory lines vs LOADED official rules for the pay date. Never blocks
    posting and never changes a payslip value; unloaded rules show as "not checked" (FR-STAT-04)."""
    from finsight.income.service import status_on
    from finsight.statutory.service import cross_check

    if ps.income_source_id is None or ps.period_end is None:
        return []
    st = status_on(db, ps.income_source_id, ps.period_end)
    items = items_of(db, ps)
    amounts = {i.type: i.amount for i in items if i.side == "employee_deduction" and i.type}
    gross = sum((i.amount for i in items if i.side == "earning"), ZERO)
    found = cross_check(
        db,
        on=ps.period_end,
        wage=gross,
        items=amounts,
        worker_status=st.worker_status if st else "unknown",
        participation=st.skbbk_participation if st else "unknown",
    )
    return [Check(f"statutory_{f.item}", STATUS_MAP[f.status], f.detail) for f in found]


def get(db, ps_id):
    from finsight.core.errors import NotFound
    from finsight.imports.models import PayslipImport

    ps = db.get(PayslipImport, ps_id, with_for_update=True)
    if ps is None:
        raise NotFound("payslip_not_found", "That payslip doesn't exist.")
    return ps


def _staged(ps):
    from finsight.core.errors import Conflict

    if ps.status != "staged":
        raise Conflict("payslip_not_staged", "This payslip was already posted or rejected.")


def edit_header(db, ps, changes: dict):
    from finsight.core.errors import Unprocessable
    from finsight.imports.service import audit

    _staged(ps)
    allowed = (
        "income_source_id",
        "period_start",
        "period_end",
        "pay_date",
        "stated_gross",
        "stated_total_deductions",
        "stated_net",
    )
    for k, v in changes.items():
        if k not in allowed:
            raise Unprocessable("field_invalid", f"{k} can't be edited.")
        audit(db, "payslip_header_edit", payslip_id=ps.id, field=k, old=getattr(ps, k), new=v)
        setattr(ps, k, v)
    return refresh(db, ps)


def edit_item(db, item, changes: dict):
    from finsight.core.errors import Unprocessable
    from finsight.imports.service import audit
    from finsight.income.service import DEDUCTION_ACCOUNTS, EARNING_ACCOUNTS, EMPLOYER_LINES

    ps = get(db, item.payslip_id)
    _staged(ps)
    valid = {
        "earning": EARNING_ACCOUNTS,
        "employee_deduction": DEDUCTION_ACCOUNTS,
        "employer_contribution": EMPLOYER_LINES,
    }
    for k, v in changes.items():
        if k not in ("type", "amount"):
            raise Unprocessable("field_invalid", f"{k} can't be edited.")
        if k == "type" and v not in valid[item.side]:
            raise Unprocessable("line_type_invalid", "Choose a valid type for this line.")
        audit(db, "payslip_item_edit", item_id=item.id, field=k, old=getattr(item, k), new=v)
        setattr(item, k, v)
    item.edited = True
    db.flush()
    return refresh(db, ps)


def post(db, ps):
    """Accept the payslip → the existing income service (payslip-first record, or a non-cash breakdown of an
    already-recorded deposit: AT-120/129). Salary is counted once; nothing touches cash (INV-09a)."""
    from sqlalchemy import select

    from finsight.core.errors import Conflict
    from finsight.imports.models import Document
    from finsight.imports.service import drop_work_copy
    from finsight.income import service as income
    from finsight.income.models import IncomeRecord
    from finsight.ledger import service as ledger

    _staged(ps)
    refresh(db, ps)
    if ps.readiness != "ready":
        raise Conflict(
            "payslip_not_valid",
            "This payslip doesn't add up yet. Fix the lines first.",
            failing=[c["check"] for c in ps.validation if c["status"] == "fail"],
        )
    items = items_of(db, ps)
    bd = {
        "earnings": [{"type": i.type, "amount": i.amount} for i in items if i.side == "earning"],
        "employee_deductions": [
            {"type": i.type, "amount": i.amount} for i in items if i.side == "employee_deduction" and i.amount > 0
        ],
        "employer_contributions": [
            {"type": i.type, "amount": i.amount} for i in items if i.side == "employer_contribution" and i.amount > 0
        ],
        "stated_net": ps.stated_net,
    }
    rec = db.scalar(
        select(IncomeRecord).where(
            IncomeRecord.income_source_id == ps.income_source_id,
            IncomeRecord.pay_period_start == ps.period_start,
            IncomeRecord.pay_period_end == ps.period_end,
        )
    )
    with ledger.posting_source("import"):
        if rec is None:
            rec = income.create_record(
                db, source_id=ps.income_source_id, period_start=ps.period_start, period_end=ps.period_end, breakdown=bd
            )
        else:
            rec = income.add_breakdown(db, rec.id, bd)
    from finsight.statutory.service import infer_skbbk_participation

    inferred = infer_skbbk_participation(
        db, ps.income_source_id, ps.period_start, any(i.type == "skbbk" and i.amount > 0 for i in items)
    )
    if inferred:
        from finsight.imports.service import audit

        audit(
            db,
            "skbbk_participation_inferred",
            income_source_id=ps.income_source_id,
            value=inferred,
            effective_from=ps.period_start,
        )
    ps.status, ps.income_record_id, ps.posted_at = "posted", rec.id, _now()
    doc = db.get(Document, ps.document_id)
    doc.status = "posted"
    drop_work_copy(doc)
    db.flush()
    return ps


def reject(db, ps, reason: str):
    from finsight.imports.models import Document
    from finsight.imports.service import audit, drop_work_copy

    _staged(ps)
    ps.status = "rejected"
    audit(db, "payslip_rejected", payslip_id=ps.id, reason=reason)
    doc = db.get(Document, ps.document_id)
    doc.status = "rejected"
    drop_work_copy(doc)
    db.flush()
    return ps
