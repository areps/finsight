"""Strict, versioned proposal schemas (CR-009). Claude fills these through tools; the server validates every field.

Two levels:
- *well-formed*: every value present has the right type and range (else the proposal is `invalid`, nothing saved);
- *complete*: every field needed to act is present. Missing fields stay `null` and the owner fills them —
  nothing is ever invented (no opening balance, rate, date, split or statutory figure).

Account references are either an existing account id (UUID) or the `ref` of another proposal in the same
conversation (e.g. "a1"), which must be confirmed first."""

import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = 1

AccountKind = Literal["bank", "cash", "ewallet", "credit_card", "loan", "bnpl"]
LoanType = Literal["housing", "personal", "hire_purchase", "asbf", "ptptn", "non_bank", "other"]
Action = Literal[
    "spend",
    "refund",
    "transfer",
    "ewallet_reload",
    "card_repayment",
    "loan_repayment",
    "shared_purchase",
    "reimbursement_received",
    "money_from_unknown",
    "other_income",
]
INCOME_CODES = {"4210", "4220", "4290", "4310", "4320", "4400"}


def _money(v):
    if v is None:
        return v
    d = Decimal(str(v))
    if d != d.quantize(Decimal("0.01")):
        raise ValueError("money has at most 2 decimal places")
    return d.quantize(Decimal("0.01"))


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Other(_Base):
    name: str = Field(min_length=1, max_length=80)
    amount: Decimal = Field(gt=0)

    @field_validator("amount")
    @classmethod
    def _money_fields(cls, v):
        return _money(v)


class AccountP(_Base):
    kind: AccountKind | None = None
    nickname: str | None = Field(None, min_length=1, max_length=60)
    last4: str | None = Field(None, pattern=r"^\d{4}$")
    loan_type: LoanType | None = None
    is_islamic: bool = False
    opening_balance: Decimal | None = Field(None, ge=0)
    opening_date: dt.date | None = None
    no_opening_balance: bool = False  # only the owner sets this (an explicit "starts at RM0")
    credit_limit: Decimal | None = Field(None, gt=0)
    statement_day: int | None = Field(None, ge=1, le=31)
    due_day: int | None = Field(None, ge=1, le=31)

    @field_validator("opening_balance", "credit_limit")
    @classmethod
    def _money_fields(cls, v):
        return _money(v)

    def missing(self) -> list[str]:
        out = [f for f in ("kind", "nickname") if getattr(self, f) is None]
        if self.kind == "loan" and self.loan_type is None:
            out.append("loan_type")
        if not self.no_opening_balance:
            out += [f for f in ("opening_balance", "opening_date") if getattr(self, f) is None]
        return out

    def refs(self) -> list[str]:
        return []


class IncomeSourceP(_Base):
    name: str | None = Field(None, min_length=1, max_length=80)
    employer: str | None = Field(None, max_length=120)
    deposit_account: str | None = None
    payday_day: int | None = Field(None, ge=1, le=31)
    worker_status: Literal["local", "foreign", "unknown"] = "unknown"

    def missing(self) -> list[str]:
        return [f for f in ("name", "deposit_account") if getattr(self, f) is None]

    def refs(self) -> list[str]:
        return [self.deposit_account] if self.deposit_account else []


class CommitmentP(_Base):
    kind: Literal["subscription", "recurring_bill", "insurance", "other_scheduled"] | None = None
    label: str | None = Field(None, min_length=1, max_length=80)
    cadence: Literal["weekly", "fortnightly", "monthly", "quarterly", "annual"] | None = None
    start_date: dt.date | None = None
    provider: str | None = Field(None, max_length=80)
    funding_account: str | None = None
    due_day: int | None = Field(None, ge=1, le=31)
    amount_kind: Literal["fixed", "variable"] = "fixed"
    expected_amount: Decimal | None = Field(None, gt=0)
    amount_min: Decimal | None = Field(None, gt=0)
    amount_max: Decimal | None = Field(None, gt=0)
    category_code: str | None = None

    @field_validator("expected_amount", "amount_min", "amount_max")
    @classmethod
    def _money_fields(cls, v):
        return _money(v)

    def missing(self) -> list[str]:
        out = [f for f in ("kind", "label", "cadence", "start_date", "funding_account") if getattr(self, f) is None]
        if self.amount_kind == "fixed" and self.expected_amount is None:
            out.append("expected_amount")
        if self.amount_kind == "variable" and (self.amount_min is None or self.amount_max is None):
            out += [f for f in ("amount_min", "amount_max") if getattr(self, f) is None]
        return out

    def refs(self) -> list[str]:
        return [self.funding_account] if self.funding_account else []


class BnplPlanP(_Base):
    bnpl_account: str | None = None
    provider: str | None = Field(None, max_length=60)
    purchase_date: dt.date | None = None
    purchase_amount: Decimal | None = Field(None, gt=0)
    count: int | None = Field(None, ge=1, le=60)
    first_due_date: dt.date | None = None
    cadence: Literal["weekly", "fortnightly", "monthly"] = "monthly"
    merchant: str | None = Field(None, max_length=80)
    category_code: str | None = None

    @field_validator("purchase_amount")
    @classmethod
    def _money_fields(cls, v):
        return _money(v)

    def missing(self) -> list[str]:
        need = ("bnpl_account", "provider", "purchase_date", "purchase_amount", "count", "first_due_date")
        return [f for f in need if getattr(self, f) is None]

    def refs(self) -> list[str]:
        return [self.bnpl_account] if self.bnpl_account else []


# fields each action needs before it can be confirmed
TXN_NEEDS: dict[str, tuple[str, ...]] = {
    "spend": ("date", "amount", "from_account", "description"),
    "refund": ("date", "amount", "to_account", "description"),
    "transfer": ("date", "amount", "from_account", "to_account"),
    "ewallet_reload": ("date", "amount", "from_account", "to_account"),
    "card_repayment": ("date", "amount", "from_account", "to_account"),
    "loan_repayment": ("date", "amount", "from_account", "to_account"),
    "shared_purchase": ("date", "amount", "from_account", "my_share", "others"),
    "reimbursement_received": ("date", "amount", "to_account", "person"),
    "money_from_unknown": ("date", "amount", "to_account"),
    "other_income": ("date", "amount", "to_account", "income_code", "description"),
}


class TransactionP(_Base):
    action: Action
    date: dt.date | None = None
    amount: Decimal | None = Field(None, gt=0)
    description: str | None = Field(None, max_length=200)
    from_account: str | None = None  # money leaves / card charged
    to_account: str | None = None  # money arrives / card or loan being paid / eWallet being topped up
    category_code: str | None = None
    merchant: str | None = Field(None, max_length=80)
    my_share: Decimal | None = Field(None, ge=0)
    others: list[Other] | None = None
    person: str | None = Field(None, max_length=80)
    income_code: str | None = None
    note: str | None = Field(None, max_length=200)
    allow_duplicate: bool = False  # only the owner sets this ("this is a separate one")

    @field_validator("amount", "my_share")
    @classmethod
    def _money_fields(cls, v):
        return _money(v)

    @field_validator("income_code")
    @classmethod
    def _inc(cls, v):
        if v is not None and v not in INCOME_CODES:
            raise ValueError("unknown income type")
        return v

    def missing(self) -> list[str]:
        out = [f for f in TXN_NEEDS[self.action] if getattr(self, f) in (None, [])]
        if self.action == "shared_purchase" and not out:
            total = (self.my_share or Decimal(0)) + sum((o.amount for o in self.others or []), Decimal(0))
            if total != self.amount:
                out.append("shares_must_add_up_to_amount")
        return out

    def refs(self) -> list[str]:
        return [x for x in (self.from_account, self.to_account) if x]


SCHEMAS: dict[str, type[_Base]] = {
    "account": AccountP,
    "income_source": IncomeSourceP,
    "commitment": CommitmentP,
    "bnpl_plan": BnplPlanP,
    "transaction": TransactionP,
}
SETUP_KINDS = {"account", "income_source", "commitment"}  # eligible for "Confirm all" (when independent + complete)
# fields Claude may never set: only the owner can, by editing the card
OWNER_ONLY = {"no_opening_balance", "allow_duplicate"}

TOOLS = {
    "propose_account": ("account", "Draft a bank / cash / eWallet / credit card / loan / BNPL account."),
    "propose_income_source": ("income_source", "Draft an income source (employer, payday, deposit account)."),
    "propose_commitment": ("commitment", "Draft a subscription, recurring bill or insurance commitment."),
    "propose_bnpl_plan": ("bnpl_plan", "Draft a BNPL purchase plan (SPayLater, Atome, Grab PayLater…)."),
    "propose_transaction": ("transaction", "Draft one manual transaction with its economic action."),
}


def parse(kind: str, data: dict) -> _Base:
    """Raises pydantic.ValidationError (→ invalid proposal) on anything malformed."""
    return SCHEMAS[kind].model_validate(data)


def tool_definitions() -> list[dict]:
    defs = []
    for name, (kind, desc) in TOOLS.items():
        schema = SCHEMAS[kind].model_json_schema()
        for f in OWNER_ONLY:
            schema.get("properties", {}).pop(f, None)
        schema["properties"] = {
            "ref": {"type": "string", "description": "Short id for this draft, e.g. a1, t2", "maxLength": 16},
            "why": {"type": "string", "description": "Quote the owner's words this draft comes from"},
            **schema.get("properties", {}),
        }
        schema["required"] = ["ref", "why", *schema.get("required", [])]
        schema.pop("title", None)
        defs.append({"name": name, "description": desc, "input_schema": schema})
    return defs
