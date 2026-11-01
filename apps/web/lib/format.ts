// Display-only formatting. Money arrives from the API as decimal strings; we never do arithmetic on it here.

export function rm(value: string | null | undefined, opts: { sign?: boolean } = {}): string {
  if (value === null || value === undefined || value === "") return "—";
  let s = String(value).trim();
  let neg = false;
  if (s.startsWith("-")) {
    neg = true;
    s = s.slice(1);
  }
  const [intPart, frac = ""] = s.split(".");
  const grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const cents = (frac + "00").slice(0, 2);
  const body = `RM${grouped}.${cents}`;
  if (neg) return `−${body}`;
  return opts.sign && !isZero(value) ? `+${body}` : body;
}

export function isZero(value: string | null | undefined): boolean {
  return !value || /^-?0*(\.0*)?$/.test(String(value));
}

export function isNegative(value: string | null | undefined): boolean {
  return !!value && String(value).trim().startsWith("-") && !isZero(value);
}

export function shortDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const [y, m, d] = iso.split("-").map(Number);
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return `${d} ${months[m - 1]} ${y}`;
}

export function todayISO(): string {
  const d = new Date();
  const tz = d.getTimezoneOffset();
  return new Date(d.getTime() - tz * 60000).toISOString().slice(0, 10);
}

export function monthISO(): string {
  return todayISO().slice(0, 7);
}

export const KIND_LABEL: Record<string, string> = {
  bank: "Bank",
  cash: "Cash",
  ewallet: "eWallet",
  credit_card: "Credit card",
  loan: "Loan",
  bnpl: "Buy now pay later",
  investment: "Investment",
  property: "Property",
  other: "Other",
};

export const EVENT_LABEL: Record<string, string> = {
  spend: "Spend",
  refund: "Refund",
  transfer: "Transfer",
  ewallet_reload: "Top-up",
  card_repayment: "Card payment",
  shared_purchase: "Shared",
  reimbursement_received: "Payback",
  money_received_unknown: "Unknown money",
  income_other: "Income",
  loan_payment: "Loan payment",
  loan_allocation: "Loan split",
  loan_accrual: "Interest/profit due",
  opening_balance: "Opening balance",
  salary: "Salary",
  payslip: "Payslip",
  classify_unresolved: "Classified",
  fund_spend: "Paid from set-aside",
  fund_movement: "Set aside",
  fund_return: "Returned",
  epf_reconciliation: "EPF",
  charge: "Bank/card charge",
  charge_reversal: "Charge refunded",
};
