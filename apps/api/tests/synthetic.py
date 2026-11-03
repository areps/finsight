"""Synthetic statement documents for tests and golden fixtures. Entirely fictional: "REFERENCE BANK (SYNTHETIC)",
made-up merchants, masked numbers. Never real statements (CLAUDE.md conventions).

A spec renders to a text-layer PDF (T1), a scanned image-only PDF / PNG / JPEG (T2), a CSV (T0), an encrypted PDF,
and its ground truth. Fault switches plant the defects the validation engine must catch (AT-117/118/119)."""

import io
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

D = lambda x: Decimal(str(x)).quantize(Decimal("0.01"))  # noqa: E731


@dataclass
class Row:
    on: date
    desc: str
    amount: Decimal
    direction: str  # debit | credit
    line_type: str = "other"


@dataclass
class Spec:
    rows: list[Row]
    opening: Decimal
    period_start: date
    period_end: date
    last4: str = "1234"
    kind: str = "bank"  # bank | card
    rows_per_page: int = 22
    # planted faults
    break_running_at: int | None = None  # 1-based row whose printed balance is wrong
    drop_page: int | None = None  # page omitted from the file (page numbers still say "of N")
    wrong_printed: dict = field(default_factory=dict)  # e.g. {"FEES": "12.00"} for a card component
    drift: bool = False  # header renamed: the layout has changed

    def balances(self) -> list[Decimal]:
        out, b = [], self.opening
        for r in self.rows:
            delta = r.amount if r.direction == "credit" else -r.amount
            b = b - delta if self.kind == "card" else b + delta
            out.append(b)
        return out

    @property
    def closing(self) -> Decimal:
        return self.balances()[-1] if self.rows else self.opening

    def total(self, direction: str) -> Decimal:
        return sum((r.amount for r in self.rows if r.direction == direction), D(0))

    def truth(self) -> dict:
        return {
            "lines": [
                {"txn_date": r.on.isoformat(), "description": r.desc, "amount": str(r.amount), "direction": r.direction}
                for r in self.rows
            ]
        }


def _fmt(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def _amt(v: Decimal) -> str:
    return f"{v:,.2f}"


def _pdf():
    from fpdf import FPDF

    pdf = FPDF(unit="pt", format="A4")
    pdf.set_creation_date(datetime(2026, 1, 1))  # noqa: DTZ001 - deterministic bytes
    pdf.set_auto_page_break(False)
    pdf.set_font("Helvetica", size=9)
    return pdf


def _right(pdf, x_right: float, y: float, s: str) -> None:
    pdf.text(x_right - pdf.get_string_width(s), y, s)


def bank_pdf(spec: Spec) -> bytes:
    pdf = _pdf()
    bals = spec.balances()
    pages = [spec.rows[i : i + spec.rows_per_page] for i in range(0, len(spec.rows), spec.rows_per_page)] or [[]]
    n_pages = len(pages)
    COL = {"DEBIT": 390, "CREDIT": 470, "BALANCE": 555}
    idx = 0
    for pno, chunk in enumerate(pages, 1):
        if pno == spec.drop_page:
            idx += len(chunk)
            continue
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 11)
        pdf.text(40, 50, "REFERENCE BANK (SYNTHETIC)")
        pdf.set_font("Helvetica", size=9)
        _right(pdf, 555, 50, f"Page {pno} of {n_pages}")
        y = 70
        if pno == 1:
            for s in (
                "STATEMENT OF ACCOUNT",
                f"Account Number: XXXX-XXXX-{spec.last4}",
                f"Statement Period: {_fmt(spec.period_start)} - {_fmt(spec.period_end)}",
                f"Opening Balance: {_amt(spec.opening)}",
            ):
                pdf.text(40, y, s)
                y += 14
            y += 6
        pdf.set_font("Helvetica", "B", 9)
        pdf.text(40, y, "DATE")
        pdf.text(110, y, "DESCRIPTION")
        for name, x in COL.items():
            _right(pdf, x, y, "BAL." if (name == "BALANCE" and spec.drift) else name)
        pdf.set_font("Helvetica", size=9)
        y += 16
        for r in chunk:
            idx += 1
            bal = bals[idx - 1] + (D(10) if idx == spec.break_running_at else 0)
            pdf.text(40, y, _fmt(r.on))
            pdf.text(110, y, r.desc)
            _right(pdf, COL["DEBIT" if r.direction == "debit" else "CREDIT"], y, _amt(r.amount))
            _right(pdf, COL["BALANCE"], y, _amt(bal))
            y += 15
        if pno == n_pages:
            y += 10
            for s in (
                f"Total Debits: {_amt(spec.total('debit'))}",
                f"Total Credits: {_amt(spec.total('credit'))}",
                f"Closing Balance: {_amt(spec.closing)}",
                f"Number of transactions: {len(spec.rows)}",
            ):
                pdf.text(40, y, s)
                y += 14
    return bytes(pdf.output())


CARD_LABELS = {
    "purchase": "Purchases",
    "fee": "Fees",
    "interest_charge": "Interest",
    "payment": "Payments",
    "refund": "Refunds",
}


def card_pdf(spec: Spec, minimum: Decimal = D(50), limit: Decimal = D(10000)) -> bytes:
    minimum = min(minimum, max(spec.closing, D(0)))
    end = spec.period_end
    due = date(end.year + (end.month == 12), end.month % 12 + 1, 15)  # due the following month
    pdf = _pdf()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 11)
    pdf.text(40, 50, "REFERENCE CARD (SYNTHETIC)")
    pdf.set_font("Helvetica", size=9)
    _right(pdf, 555, 50, "Page 1 of 1")
    y = 70
    for s in (
        "CARD STATEMENT",
        f"Card Number: XXXX XXXX XXXX {spec.last4}",
        f"Statement Period: {_fmt(spec.period_start)} - {_fmt(spec.period_end)}",
        f"Statement Date: {_fmt(spec.period_end)}",
        f"Payment Due Date: {_fmt(due)}",
        f"Previous Balance: {_amt(spec.opening)}",
        f"Minimum Payment: {_amt(minimum)}",
        f"Credit Limit: {_amt(limit)}",
    ):
        pdf.text(40, y, s)
        y += 14
    y += 6
    pdf.set_font("Helvetica", "B", 9)
    pdf.text(40, y, "DATE")
    pdf.text(110, y, "DESCRIPTION")
    _right(pdf, 520, y, "AMOUNT")
    pdf.set_font("Helvetica", size=9)
    y += 16
    for r in spec.rows:
        pdf.text(40, y, _fmt(r.on))
        pdf.text(110, y, r.desc)
        _right(pdf, 520, y, _amt(r.amount))
        if r.direction == "credit":
            pdf.text(530, y, "CR")
        y += 15
    y += 10
    pdf.set_font("Helvetica", "B", 9)
    pdf.text(40, y, "SUMMARY")
    pdf.set_font("Helvetica", size=9)
    y += 14
    for lt, label in CARD_LABELS.items():
        v = spec.wrong_printed.get(label.upper()) or _amt(sum((r.amount for r in spec.rows if r.line_type == lt), D(0)))
        pdf.text(40, y, f"{label} {v}")
        y += 14
    pdf.text(40, y + 4, f"New Balance: {_amt(spec.closing)}")
    return bytes(pdf.output())


def render(spec: Spec) -> bytes:
    return card_pdf(spec) if spec.kind == "card" else bank_pdf(spec)


def encrypt(pdf_bytes: bytes, password: str) -> bytes:
    import pikepdf

    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(pdf_bytes)) as pdf:
        pdf.save(out, encryption=pikepdf.Encryption(user=password, owner=password + "-owner", R=6))
    return out.getvalue()


def _page_images(pdf_bytes: bytes, dpi: int = 200):
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(pdf_bytes)
    try:
        return [doc[i].render(scale=dpi / 72, grayscale=True).to_pil() for i in range(len(doc))]
    finally:
        doc.close()


def scanned_pdf(pdf_bytes: bytes) -> bytes:
    """Image-only PDF (no text layer): what a scanner produces."""
    from fpdf import FPDF

    out = FPDF(unit="pt", format="A4")
    out.set_creation_date(datetime(2026, 1, 1))  # noqa: DTZ001
    for img in _page_images(pdf_bytes):
        out.add_page()
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        out.image(buf, x=0, y=0, w=595.28, h=841.89)
    return bytes(out.output())


def image(
    pdf_bytes: bytes, fmt: str = "JPEG", *, dpi: int = 200, skew: float = 0.0, noise: int = 0, quality: int = 90
) -> bytes:
    """A photo/scan of page 1. `skew` (degrees), `noise` (pixel jitter) and low `quality` degrade it like a phone
    photo, so OCR accuracy isn't only measured on clean renders. Deterministic (fixed seed)."""
    import random

    from PIL import Image

    img = _page_images(pdf_bytes, dpi)[0]
    if skew:
        img = img.rotate(skew, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
    if noise:
        rnd = random.Random(7)  # noqa: S311 - test data, not security
        px = img.load()
        for _ in range(img.width * img.height // 40):
            x, y = rnd.randrange(img.width), rnd.randrange(img.height)
            px[x, y] = max(0, min(255, px[x, y] + rnd.randint(-noise, noise)))
    buf = io.BytesIO()
    img.save(buf, format=fmt, **({"quality": quality} if fmt == "JPEG" else {}))
    return buf.getvalue()


def bank_csv(spec: Spec, balances: bool = True) -> bytes:
    head = "Date,Description,Debit,Credit" + (",Balance" if balances else "")
    rows = [head]
    for r, b in zip(spec.rows, spec.balances(), strict=True):
        dr = str(r.amount) if r.direction == "debit" else ""
        cr = str(r.amount) if r.direction == "credit" else ""
        rows.append(f"{_fmt(r.on)},{r.desc},{dr},{cr}" + (f",{b}" if balances else ""))
    return ("\n".join(rows) + "\n").encode()


# ------------------------------------------------------------------ canonical datasets
def october_bank(**kw) -> Spec:
    OCT = lambda d: date(2026, 10, d)  # noqa: E731
    rows = [
        Row(OCT(2), "GRAB FOOD KL", D("25.50"), "debit"),
        Row(OCT(3), "SALARY ACME SDN BHD", D("5000.00"), "credit"),
        Row(OCT(5), "PAYMENT TO AMEX CARD", D("1200.00"), "debit"),
        Row(OCT(6), "TNG EWALLET RELOAD", D("200.00"), "debit"),
        Row(OCT(8), "AEON BIG SUBANG", D("143.20"), "debit"),
        Row(OCT(10), "DUITNOW FROM BEN TAN", D("48.00"), "credit"),
        Row(OCT(12), "SERVICE CHARGE", D("1.00"), "debit", "fee"),
        Row(OCT(15), "TRANSFER FROM FATHER", D("3000.00"), "credit"),
        Row(OCT(18), "LAW FIRM PAYMENT", D("2800.00"), "debit"),
        Row(OCT(31), "HIBAH CREDITED", D("3.12"), "credit", "interest_earned"),
    ]
    return Spec(rows=rows, opening=D("4000.00"), period_start=OCT(1), period_end=OCT(31), **kw)


def october_card(**kw) -> Spec:
    OCT = lambda d: date(2026, 10, d)  # noqa: E731
    rows = [
        Row(OCT(2), "ZUS COFFEE MID VALLEY", D("60.00"), "debit", "purchase"),
        Row(OCT(4), "TNG DIGITAL RELOAD", D("200.00"), "debit", "purchase"),
        Row(OCT(5), "PAYMENT - THANK YOU", D("1200.00"), "credit", "payment"),
        Row(OCT(9), "SHOPEE MALAYSIA", D("89.90"), "debit", "purchase"),
        Row(OCT(11), "REFUND SHOPEE MALAYSIA", D("19.90"), "credit", "refund"),
        Row(OCT(20), "LATE CHARGE", D("10.00"), "debit", "fee"),
        Row(OCT(25), "FINANCE CHARGE", D("15.25"), "debit", "interest_charge"),
    ]
    return Spec(
        rows=rows,
        opening=D("1500.00"),
        period_start=date(2026, 9, 26),
        period_end=OCT(25),
        kind="card",
        last4="5678",
        **kw,
    )


# ------------------------------------------------------------------ payslips (synthetic employer layout)
@dataclass
class Payslip:
    period_start: date
    period_end: date
    pay_date: date
    earnings: list[tuple[str, Decimal]]
    deductions: list[tuple[str, Decimal]]
    employer: list[tuple[str, Decimal]]
    ytd: dict[str, Decimal] = field(default_factory=dict)
    net_override: Decimal | None = None  # planted fault: printed net ≠ gross − deductions (AT-84)
    employer_name: str = "ACME SDN BHD (SYNTHETIC)"

    @property
    def gross(self) -> Decimal:
        return sum((a for _, a in self.earnings), D(0))

    @property
    def total_deductions(self) -> Decimal:
        return sum((a for _, a in self.deductions), D(0))

    @property
    def net(self) -> Decimal:
        return self.net_override if self.net_override is not None else self.gross - self.total_deductions


def payslip_pdf(p: Payslip) -> bytes:
    pdf = _pdf()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 11)
    pdf.text(40, 50, "PAYSLIP (SYNTHETIC)")
    pdf.set_font("Helvetica", size=9)
    y = 70
    for s in (
        f"Employer: {p.employer_name}",
        "Employee: SYNTHETIC EMPLOYEE",
        f"Pay Period: {_fmt(p.period_start)} - {_fmt(p.period_end)}",
        f"Pay Date: {_fmt(p.pay_date)}",
    ):
        pdf.text(40, y, s)
        y += 14
    for title, rows in (("EARNINGS", p.earnings), ("DEDUCTIONS", p.deductions), ("EMPLOYER CONTRIBUTIONS", p.employer)):
        y += 8
        pdf.set_font("Helvetica", "B", 9)
        pdf.text(40, y, title)
        pdf.set_font("Helvetica", size=9)
        y += 15
        for label, amt in rows:
            pdf.text(60, y, label)
            _right(pdf, 400, y, _amt(amt))
            y += 14
    y += 10
    for s in (
        f"Gross Pay: {_amt(p.gross)}",
        f"Total Deductions: {_amt(p.total_deductions)}",
        f"Net Pay: {_amt(p.net)}",
    ):
        pdf.text(40, y, s)
        y += 14
    for k, label in (("gross", "YTD Gross"), ("employee_epf", "YTD EPF"), ("pcb", "YTD PCB")):
        if k in p.ytd:
            pdf.text(40, y, f"{label}: {_amt(p.ytd[k])}")
            y += 14
    return bytes(pdf.output())


def september_payslip(**kw) -> Payslip:
    """Figures are synthetic and NOT checked against statutory tables (FR-STAT rows unverified, OI-14)."""
    args = dict(
        period_start=date(2026, 9, 1),
        period_end=date(2026, 9, 30),
        pay_date=date(2026, 9, 28),
        earnings=[("Basic Salary", D("5900.00")), ("Transport Allowance", D("300.00"))],
        deductions=[("EPF", D("682.00")), ("SOCSO", D("29.75")), ("EIS", D("11.90")), ("PCB", D("251.00"))],
        employer=[("EPF Employer", D("744.00")), ("SOCSO Employer", D("104.15")), ("EIS Employer", D("11.90"))],
        ytd={"gross": D("55800.00"), "employee_epf": D("6138.00"), "pcb": D("2259.00")},
    )
    args.update(kw)
    return Payslip(**args)


def mtdytd_payslip_pdf(p: Payslip) -> bytes:
    """Replica of the owner's employer payslip layout (2026-11-03): earnings and employee deductions on the left;
    an "MTD / YTD" block for E.P.F, SOCSO, E.I.S and Tax on the right. PCB isn't in the left list — it appears
    under Tax, and the printed Total Deduction includes it. Fictional values only."""
    pdf = _pdf()
    pdf.add_page()
    pdf.set_font("Helvetica", size=7)
    ded = dict(p.deductions)
    emp = {k.split()[0].upper(): v for k, v in p.employer}
    pcb = ded.get("PCB", D(0))
    left_ded = [(k, v) for k, v in p.deductions if k != "PCB"]
    total_ded = sum((v for _, v in p.deductions), D(0))
    ytd = {
        "EPF": p.ytd.get("employee_epf"),
        "SOCSO": p.ytd.get("socso"),
        "EIS": p.ytd.get("eis"),
        "PCB": p.ytd.get("pcb"),
    }
    mon = p.period_end.strftime("%b %Y")
    pdf.text(23, 31, "SYNTHCO SDN BHD")
    pdf.text(270, 31, "PAYSLIP")
    pdf.text(503, 31, "Date :")
    pdf.text(541, 31, p.pay_date.strftime("%d/%m/%Y"))
    pdf.text(23, 46, "Pay Period Date :")
    pdf.text(153, 46, "To")
    pdf.text(284, 46, mon)
    pdf.text(23, 59, "Employee No : S-0001  Name: SYNTHETIC EMPLOYEE")
    pdf.text(448, 59, "Payment Method: Bank Transfer")
    pdf.text(500, 74, "MTD")
    pdf.text(561, 74, "YTD")
    y = 74
    for i, (k, v) in enumerate(p.earnings):
        pdf.text(23, y, k)
        if i == 0:
            pdf.text(273, y, "RM")
        _right(pdf, 360, y, _amt(v))
        y += 13
    right = [
        ("E.P.F", 92),
        ("EMPLOYEE", 107, ded.get("EPF"), ytd["EPF"]),
        ("EMPLOYER", 119, emp.get("EPF"), None),
        ("SOCSO", 155),
        ("EMPLOYEE", 170, ded.get("SOCSO"), ytd["SOCSO"]),
        ("EMPLOYER", 182, emp.get("SOCSO"), None),
        ("E.I.S", 221),
        ("EMPLOYEE", 233, ded.get("EIS"), ytd["EIS"]),
        ("EMPLOYER", 246, emp.get("EIS"), None),
        ("Tax", 283),
        ("EMPLOYEE", 299, pcb, ytd["PCB"]),
    ]
    for r in right:
        if len(r) == 2:
            pdf.text(478, r[1], r[0])
            continue
        who, ry, mtd, yt = r
        pdf.text(398, ry, who)
        pdf.text(451, ry, ":")
        _right(pdf, 530, ry, _amt(mtd or D(0)))
        if yt is not None:
            _right(pdf, 590, ry, _amt(yt))
    gy = max(y + 4, 200)
    pdf.text(23, gy, "GROSS PAY")
    _right(pdf, 360, gy, _amt(p.gross))
    pdf.text(23, gy + 12, "Less :")
    y = gy + 24
    for k, v in left_ded:
        pdf.text(59, y, f"Employee {k}")
        _right(pdf, 330, y, _amt(v))
        y += 12
    y = max(y + 6, 336)
    pdf.text(59, y, "Total Deduction")
    _right(pdf, 360, y, _amt(total_ded))
    pdf.text(23, y + 14, "Net Pay")
    _right(pdf, 360, y + 14, _amt(p.net))
    pdf.text(23, y + 31, "PCB: Current:")
    _right(pdf, 120, y + 31, _amt(pcb))
    return bytes(pdf.output())


def april_mtdytd_payslip(**kw) -> Payslip:
    args = dict(
        period_start=date(2026, 4, 1),
        period_end=date(2026, 4, 30),
        pay_date=date(2026, 4, 28),
        earnings=[("Basic Salary", D("4200.00"))],
        deductions=[("EPF", D("462.00")), ("SOCSO", D("20.75")), ("EIS", D("8.30")), ("PCB", D("35.00"))],
        employer=[("EPF Employer", D("546.00")), ("SOCSO Employer", D("72.65")), ("EIS Employer", D("8.30"))],
        ytd={"employee_epf": D("1848.00"), "socso": D("83.00"), "eis": D("33.20"), "pcb": D("140.00")},
        employer_name="SYNTHCO SDN BHD",
    )
    args.update(kw)
    return Payslip(**args)


# ------------------------------------------------------------------ Maybank layout replicas (fictional data only)
# Same structure as the owner's Maybank statements (positions, labels, number formats); every value is invented.
def maybank_savings_pdf(spec: Spec, *, rows_per_page: int = 14) -> bytes:
    pdf = _pdf()
    bals = spec.balances()
    chunks = [spec.rows[i : i + rows_per_page] for i in range(0, len(spec.rows), rows_per_page)] or [[]]
    acct = "-".join(["000000", "00" + spec.last4])
    idx = 0
    for pno, chunk in enumerate(chunks, 1):
        pdf.add_page()
        pdf.set_font("Helvetica", size=7)
        pdf.text(214, 40, "Maybank Islamic Berhad (000000-X)")
        pdf.text(321, 60, "MUKA/PAGE")
        pdf.text(371, 60, ":")
        pdf.text(480, 60, str(pno))
        pdf.text(76, 80, "SYNTHETIC ACCOUNT HOLDER")
        pdf.text(300, 80, "STATEMENT DATE :")
        pdf.text(449, 80, spec.period_end.strftime("%d/%m/%y"))
        pdf.text(300, 92, "NOMBOR AKAUN :")
        pdf.text(423, 92, acct)
        pdf.text(140, 110, "URUSNIAGA AKAUN/ACCOUNT TRANSACTIONS")
        y = 122
        for x, w in (
            (37, "ENTRY DATE"),
            (160, "TRANSACTION DESCRIPTION"),
            (325, "TRANSACTION AMOUNT"),
            (415, "STATEMENT BALANCE"),
        ):
            pdf.text(x, y, w)
        y += 12
        if pno == 1:
            pdf.text(88, y, "BEGINNING BALANCE")
            _right(pdf, 480, y, _amt(spec.opening))
            y += 11
        for r in chunk:
            idx += 1
            pdf.text(43, y, r.on.strftime("%d/%m/%y"))
            pdf.text(88, y, r.desc)
            _right(pdf, 392, y, _amt(r.amount) + ("+" if r.direction == "credit" else "-"))
            _right(pdf, 480, y, _amt(bals[idx - 1]))
            y += 10
            pdf.text(95, y, "SYNTHETIC REF")  # wrapped description line, as Maybank prints counterparty/ref
            y += 11
        if pno == len(chunks):
            for label, v in (
                ("ENDING BALANCE", spec.closing),
                ("TOTAL CREDIT", spec.total("credit")),
                ("TOTAL DEBIT", spec.total("debit")),
            ):
                pdf.text(88, y, label)
                pdf.text(150, y, ":")
                _right(pdf, 392, y, _amt(v))
                y += 11
        pdf.text(25, y + 12, "Perhatian / Note")
        pdf.text(39, y + 22, "All items and balances shown will be considered correct (synthetic).")
    return bytes(pdf.output())


def maybank_card_pdf(spec: Spec, minimum: Decimal = D("50.00"), limit: str = "9,000") -> bytes:
    pdf = _pdf()
    pdf.add_page()
    pdf.set_font("Helvetica", size=7)
    end = spec.period_end
    due = date(end.year + (end.month == 12), end.month % 12 + 1, 20)
    pdf.text(182, 40, "STATEMENT OF CREDIT CARD ACCOUNT")
    pdf.text(181, 50, "PENYATA AKAUN KAD KREDIT")
    pdf.text(475, 40, "Maybank Islamic Berhad")
    pdf.set_font("Helvetica", size=5)
    pdf.text(402, 70, "Statement Date")
    pdf.text(491, 70, "Payment Due Date")
    pdf.set_font("Helvetica", size=7)
    pdf.text(414, 80, end.strftime("%d %b %y").upper())
    pdf.text(521, 80, due.strftime("%d %b %y").upper())
    pdf.text(36, 110, "Account Number/Nombor Akaun")
    pdf.text(182, 110, "Current Balance/Baki Semasa")
    pdf.text(314, 110, "Minimum Payment/Bayaran Minima")
    for x, g in zip((52, 74, 95, 117), ["0000", "0000", "0000", spec.last4], strict=True):
        pdf.text(x, 120, g)
    _right(pdf, 290, 120, _amt(spec.closing))
    _right(pdf, 440, 120, _amt(min(minimum, spec.closing)))
    y = 150
    pdf.text(27, y, "Posting Date / Transaction Date / Transaction Description / Amount(RM) /")
    y += 14
    pdf.text(166, y, "VISA SYNTHETIC CARD : " + " ".join(["0000", "0000", "0000", spec.last4]))
    y += 11
    pdf.text(166, y, "YOUR COMBINED FACILITY LIMIT (RM)")
    pdf.text(404, y, limit)
    y += 11
    pdf.text(166, y, "YOUR PREVIOUS STATEMENT BALANCE")
    _right(pdf, 570, y, _amt(spec.opening))
    y += 11
    for r in spec.rows:
        pdf.text(42, y, r.on.strftime("%d/%m"))
        pdf.text(113, y, r.on.strftime("%d/%m"))
        pdf.text(166, y, r.desc)
        pdf.text(404, y, "KUALA LUMPUR MY")
        _right(pdf, 570, y, _amt(r.amount) + ("CR" if r.direction == "credit" else ""))
        y += 11
    for label, v in (
        ("TOTAL CREDIT THIS MONTH", spec.total("credit")),
        ("TOTAL DEBIT THIS MONTH", spec.total("debit")),
    ):
        pdf.text(166, y, label)
        pdf.text(404, y, _amt(v))
        y += 11
    pdf.text(421, y, "SUB TOTAL/JUMLAH")
    _right(pdf, 570, y, _amt(spec.closing))
    return bytes(pdf.output())


def maybank_2cards_pdf(cards: list[tuple[str, Spec]], minimum: Decimal = D("50.00"), limit: str = "9,000") -> bytes:
    """Maybank "2 Cards" replica (e.g. AMEX + Mastercard on one statement): one section per card, each with its own
    card-number line, previous balance, monthly totals and sub-total — as on the owner's real statement."""
    pdf = _pdf()
    pdf.add_page()
    pdf.set_font("Helvetica", size=7)
    first = cards[0][1]
    end = first.period_end
    due = date(end.year + (end.month == 12), end.month % 12 + 1, 20)
    total = sum((sp.closing for _, sp in cards), D(0))
    pdf.text(182, 40, "STATEMENT OF CREDIT CARD ACCOUNT")
    pdf.text(181, 50, "PENYATA AKAUN KAD KREDIT")
    pdf.text(475, 40, "Maybank Berhad")
    pdf.set_font("Helvetica", size=5)
    pdf.text(402, 70, "Statement Date")
    pdf.text(491, 70, "Payment Due Date")
    pdf.set_font("Helvetica", size=7)
    pdf.text(414, 80, end.strftime("%d %b %y").upper())
    pdf.text(521, 80, due.strftime("%d %b %y").upper())
    pdf.text(36, 110, "Account Number/Nombor Akaun")
    pdf.text(182, 110, "Current Balance/Baki Semasa")
    pdf.text(314, 110, "Minimum Payment/Bayaran Minima")
    for x, g in zip((52, 74, 95, 117), ["0000", "0000", "0000", first.last4], strict=True):
        pdf.text(x, 120, g)
    _right(pdf, 290, 120, _amt(total))
    _right(pdf, 440, 120, _amt(min(minimum, total)))
    y = 150
    pdf.text(27, y, "Posting Date / Transaction Date / Transaction Description / Amount(RM) /")
    y += 14
    for name, spec in cards:
        groups = ["0000", "000000", "0" + spec.last4] if "AMEX" in name else ["0000", "0000", "0000", spec.last4]
        pdf.text(166, y, f"{name} : " + " ".join(groups))
        y += 11
        pdf.text(166, y, "YOUR COMBINED FACILITY LIMIT (RM)")
        pdf.text(404, y, limit)
        y += 11
        pdf.text(166, y, "YOUR PREVIOUS STATEMENT BALANCE")
        _right(pdf, 570, y, _amt(spec.opening))
        y += 11
        for r in spec.rows:
            pdf.text(42, y, r.on.strftime("%d/%m"))
            pdf.text(113, y, r.on.strftime("%d/%m"))
            pdf.text(166, y, r.desc)
            pdf.text(404, y, "KUALA LUMPUR MY")
            _right(pdf, 570, y, _amt(r.amount) + ("CR" if r.direction == "credit" else ""))
            y += 11
        for label, v in (
            ("TOTAL CREDIT THIS MONTH", spec.total("credit")),
            ("TOTAL DEBIT THIS MONTH", spec.total("debit")),
        ):
            pdf.text(166, y, label)
            pdf.text(404, y, _amt(v))
            y += 11
        pdf.text(421, y, "SUB TOTAL/JUMLAH")
        _right(pdf, 570, y, _amt(spec.closing))
        y += 16
    return bytes(pdf.output())


def maybank_october_2cards() -> list[tuple[str, Spec]]:
    OC = lambda d: date(2026, 10, d)  # noqa: E731
    mc = Spec(
        rows=[
            Row(OC(3), "PAYMENT - THANK YOU", D("50.00"), "credit", "payment"),
            Row(OC(6), "SYNTH PETROL STATION SHAH ALAM", D("80.00"), "debit", "purchase"),
            Row(OC(14), "SYNTH GROCER PJ", D("42.35"), "debit", "purchase"),
        ],
        opening=D("50.00"),
        period_start=date(2026, 9, 21),
        period_end=OC(20),
        kind="card",
        last4="1111",
    )
    amex = Spec(
        rows=[
            Row(OC(2), "PAYMENT - THANK YOU", D("400.00"), "credit", "payment"),
            Row(OC(4), "SYNTH ONLINE STORE KL", D("129.00"), "debit", "purchase"),
            Row(OC(9), "SYNTH CAFE BANGSAR", D("18.50"), "debit", "purchase"),
            Row(OC(9), "SYNTH CAFE BANGSAR", D("18.50"), "debit", "purchase"),
            Row(OC(12), "CASHBACK", D("5.00"), "credit", "cashback"),
        ],
        opening=D("400.00"),
        period_start=date(2026, 9, 21),
        period_end=OC(20),
        kind="card",
        last4="2222",
    )
    return [("MAYBANK 2 GOLD MASTERCARD", mc), ("MAYBANK 2 GOLD AMEX", amex)]


def maybank_october_savings() -> Spec:
    rows = [
        Row(date(2026, 10, 2), "IBK FUND TFR FR A/C", D("45.00"), "debit"),
        Row(date(2026, 10, 3), "FUND TRANSFER TO A/", D("4800.00"), "credit"),
        Row(date(2026, 10, 5), "FPX PAYMENT FR A/", D("230.50"), "debit"),
        Row(date(2026, 10, 7), "TRANSFER FROM A/C", D("8.00"), "debit"),
        Row(date(2026, 10, 9), "IBK FUND TFR FR A/C", D("1200.00"), "debit"),
        Row(date(2026, 10, 12), "MAE PYMT DEBIT", D("99.90"), "debit"),
        Row(date(2026, 10, 15), "PROFIT PAID", D("1.27"), "credit", "interest_earned"),
        Row(date(2026, 10, 18), "IBK FUND TFR FR A/C", D("12.00"), "debit"),
        Row(date(2026, 10, 18), "IBK FUND TFR FR A/C", D("12.00"), "debit"),
        Row(date(2026, 10, 22), "TRANSFER FROM A/C", D("300.00"), "credit"),
        Row(date(2026, 10, 25), "FPX PAYMENT FR A/", D("75.00"), "debit"),
        Row(date(2026, 10, 28), "IBK FUND TFR FR A/C", D("18.40"), "debit"),
        Row(date(2026, 10, 30), "TRANSFER FROM A/C", D("5.00"), "debit"),
        Row(date(2026, 10, 30), "FUND TRANSFER TO A/", D("150.00"), "credit"),
        Row(date(2026, 10, 31), "IBK FUND TFR FR A/C", D("60.00"), "debit"),
    ]
    return Spec(
        rows=rows, opening=D("1020.55"), period_start=date(2026, 10, 1), period_end=date(2026, 10, 31), last4="4321"
    )


def maybank_october_card() -> Spec:
    rows = [
        Row(date(2026, 9, 28), "SYNTH SHOP KL", D("120.00"), "debit", "purchase"),
        Row(date(2026, 10, 2), "KOPI SYNTH SDN BHD", D("9.80"), "debit", "purchase"),
        Row(date(2026, 10, 5), "PAYMENT VIA SYNTH BANK", D("650.00"), "credit", "payment"),
        Row(date(2026, 10, 9), "SYNTH STREAMING PLUS", D("54.90"), "debit", "purchase"),
        Row(date(2026, 10, 9), "SYNTH STREAMING PLUS SST FEE", D("4.39"), "debit", "fee"),
        Row(date(2026, 10, 14), "EPP SYNTH ELECTRONICS 3/12", D("200.00"), "debit", "instalment"),
    ]
    return Spec(
        rows=rows,
        opening=D("700.00"),
        period_start=date(2026, 9, 26),
        period_end=date(2026, 10, 25),
        kind="card",
        last4="8765",
    )


def uob_card_pdf(spec: Spec, *, minimum: Decimal = D("50.00"), fx: dict | None = None) -> bytes:
    """UOB layout replica. `fx` maps a row index to (currency, original amount) printed on the next line."""
    pdf = _pdf()
    pdf.add_page()
    pdf.set_font("Helvetica", size=6)
    end = spec.period_end
    due = date(end.year + (end.month == 12), end.month % 12 + 1, 15)
    pdf.text(43, 30, "United Overseas Bank (Malaysia) Bhd (SYNTHETIC)")
    pdf.text(460, 40, "STATEMENT OF ACCOUNT")
    pdf.text(43, 60, "Statement Date")
    pdf.text(145, 60, end.strftime("%d %b %y").upper())
    pdf.text(290, 60, "Minimum Payment Due")
    _right(pdf, 440, 60, _amt(min(minimum, max(spec.closing, D(0)))))
    pdf.text(43, 70, "Payment Due Date")
    pdf.text(145, 70, due.strftime("%d %b %y").upper())
    pdf.text(53, 90, "Previous Balance Credit / Payment Debit / Fees Retail Purchase Cash Advance Total Balance Due")
    retail = sum(
        (r.amount for r in spec.rows if r.direction == "debit" and r.line_type in ("purchase", "instalment")), D(0)
    )
    fees = sum(
        (r.amount for r in spec.rows if r.direction == "debit" and r.line_type not in ("purchase", "instalment")), D(0)
    )
    for x, v in zip(
        (100, 185, 270, 360, 440, 540),
        (_amt(spec.opening), _amt(spec.total("credit")), _amt(fees), _amt(retail), ".00", _amt(spec.closing)),
        strict=True,
    ):
        _right(pdf, x, 100, v)
    pdf.text(60, 120, "Transaction Date")
    pdf.text(204, 120, "Transaction Description")
    pdf.text(479, 120, "Transaction Amount")
    y = 135
    pdf.text(52, y, "UOB PLATINUM VISA **" + "-".join(["0000", "0000", "0000", spec.last4]) + "** SYNTHETIC")
    y += 10
    pdf.text(146, y, "CREDIT LIMIT RM 9,000.00")
    y += 10
    pdf.text(146, y, "PREVIOUS BALANCE")
    _right(pdf, 545, y, _amt(spec.opening))
    y += 10
    for i, r in enumerate(spec.rows):
        pdf.text(79, y, r.on.strftime("%d"))
        pdf.text(91, y, r.on.strftime("%b").upper())
        pdf.text(146, y, r.desc)
        _right(pdf, 545, y, _amt(r.amount))
        if r.direction == "credit":
            pdf.text(548, y, "CR")
        y += 10
        if fx and i in fx:
            pdf.text(146, y, fx[i][0])
            pdf.text(285, y, fx[i][1])
            y += 10
    pdf.text(178, y, "SUB-TOTAL")
    _right(pdf, 450, y, _amt(spec.closing))
    pdf.text(178, y + 10, "MINIMUM PAYMENT DUE")
    pdf.text(256, y + 22, "** END OF STATEMENT**")
    return bytes(pdf.output())


def alliance_card_pdf(cards: list[tuple[str, Spec]], *, minimum: Decimal = D("50.00")) -> bytes:
    """Alliance Bank layout replica: several cards on one statement, each with its own previous balance."""
    pdf = _pdf()
    pdf.add_page()
    pdf.set_font("Helvetica", size=6)
    end = cards[0][1].period_end
    due = date(end.year + (end.month == 12), end.month % 12 + 1, 10)
    pdf.text(47, 30, "Alliance Bank Malaysia Berhad (SYNTHETIC)")
    pdf.text(49, 50, "PAYMENT ADVICE")
    pdf.text(332, 60, "Tarikh Bayaran")
    pdf.text(498, 60, due.strftime("%d/%m/%y"))
    pdf.text(54, 70, "Tarikh Penyata")
    pdf.text(234, 70, end.strftime("%d/%m/%y"))
    pdf.add_page()
    pdf.text(47, 40, "Transaction Date")
    pdf.text(130, 40, "Posting Date")
    pdf.text(270, 40, "Transaction Description")
    pdf.text(462, 40, "Amount (RM)")
    y = 55
    total = D(0)
    for name, spec in cards:
        pdf.text(195, y, name)
        y += 10
        pdf.text(195, y, "PREVIOUS STATEMENT BALANCE")
        _right(pdf, 535, y, _amt(spec.opening))
        y += 10
        # as on the real statement: the card's payments/credits print before its card number line
        rows = [r for r in spec.rows if r.direction == "credit"] + [r for r in spec.rows if r.direction == "debit"]
        n_credit = sum(r.direction == "credit" for r in spec.rows)
        for i, r in enumerate(rows):
            if i == n_credit:
                pdf.text(195, y, name + " : " + " ".join(["0000", "0000", "0000", spec.last4]))
                y += 10
                pdf.text(195, y, "SYNTHETIC CARDHOLDER")
                y += 10
            pdf.text(59, y, r.on.strftime("%d/%m/%y"))
            pdf.text(133, y, r.on.strftime("%d/%m/%y"))
            pdf.text(195, y, r.desc)
            if r.direction == "credit":
                _right(pdf, 520, y, _amt(r.amount))
                pdf.text(522, y, "CR")
            else:
                _right(pdf, 535, y, _amt(r.amount))
            y += 10
        if n_credit == len(rows):
            pdf.text(195, y, name + " : " + " ".join(["0000", "0000", "0000", spec.last4]))
            y += 10
        pdf.text(195, y, "CHARGES THIS MONTH:")
        pdf.text(291, y, _amt(spec.total("debit")))
        y += 12
        total += spec.closing
    pdf.text(195, y, "CURRENT BALANCE")
    _right(pdf, 535, y, _amt(total))
    pdf.text(195, y + 10, "TOTAL MINIMUM PAYMENT")
    _right(pdf, 535, y + 10, _amt(min(minimum, total)))
    return bytes(pdf.output())


def uob_september() -> Spec:
    S = lambda d: date(2026, 9, d)  # noqa: E731
    rows = [
        Row(S(2), "PAYMENT REC'D WITH THANKS - SYNTH", D("800.00"), "credit", "payment"),
        Row(S(3), "CASH REBATE GRAB", D("2.50"), "credit", "cashback"),
        Row(S(4), "SYNTH FUEL STATION KL", D("60.00"), "debit", "purchase"),
        Row(S(9), "SYNTH ONLINE SUBSCRIPTION SYNTH.COM US", D("47.20"), "debit", "purchase"),
        Row(S(12), "EPP SYNTHPHONE 03/12 - 0.000%", D("150.00"), "debit", "instalment"),
        Row(S(15), "SYNTH CAFE PETALING JAYA", D("23.40"), "debit", "purchase"),
        Row(S(25), "FINANCE CHARGE", D("12.15"), "debit", "interest_charge"),
    ]
    return Spec(
        rows=rows, opening=D("1000.00"), period_start=date(2026, 8, 26), period_end=S(25), kind="card", last4="1111"
    )


def alliance_october() -> list[tuple[str, Spec]]:
    OC = lambda d: date(2026, 10, d)  # noqa: E731
    plat = Spec(
        rows=[
            Row(OC(1), "PAYMENT - THANK YOU", D("300.00"), "credit", "payment"),
            Row(OC(3), "SYNTH COFFEE SHAH ALAM MY", D("12.90"), "debit", "purchase"),
            Row(OC(8), "SYNTH MART SHAH ALAM MY", D("85.10"), "debit", "purchase"),
        ],
        opening=D("300.00"),
        period_start=date(2026, 9, 18),
        period_end=OC(17),
        kind="card",
        last4="2222",
    )
    virt = Spec(
        rows=[
            Row(OC(2), "FPX PAYMENT- THANK YOU", D("120.00"), "credit", "payment"),
            Row(OC(10), "SYNTH-MARKET ONLINE KL MY", D("199.00"), "debit", "purchase"),
        ],
        opening=D("120.00"),
        period_start=date(2026, 9, 18),
        period_end=OC(17),
        kind="card",
        last4="3333",
    )
    return [("VISA PLATINUM", plat), ("VISA VIRTUAL CREDIT CARD", virt)]
