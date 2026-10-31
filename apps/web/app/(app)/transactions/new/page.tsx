"use client";

import { ArrowLeft, ArrowLeftRight, CreditCard, Gift, HandCoins, HelpCircle, Landmark, ShoppingBag, Smartphone, Users } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useState } from "react";
import { AccountSelect, CategorySelect, useAccounts } from "@/components/pickers";
import { Alert, Button, Card, Field, Input, MoneyInput, PageHeader } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { rm, todayISO } from "@/lib/format";

const CHOICES = [
  { kind: "spend", label: "I spent money", icon: ShoppingBag, hint: "Food, shopping, bills, parking…" },
  { kind: "transfer", label: "I moved money between my accounts", icon: ArrowLeftRight, hint: "Maybank → CIMB, bank → TNG" },
  { kind: "ewallet_reload", label: "I topped up an eWallet", icon: Smartphone, hint: "From a card or bank — not spending" },
  { kind: "card_repayment", label: "I paid my credit card", icon: CreditCard, hint: "Not spending — it reduces what you owe" },
  { kind: "shared_purchase", label: "I paid for others (split)", icon: Users, hint: "e.g. ZUS order for colleagues" },
  { kind: "reimbursement_received", label: "Someone paid me back", icon: HandCoins, hint: "For a shared purchase" },
  { kind: "money_received_unknown", label: "I received money (not sure what it's for)", icon: HelpCircle, hint: "Kept aside until you decide" },
  { kind: "income_other", label: "I received other income", icon: Gift, hint: "Freelance, rental, interest…" },
  { kind: "loan_repayment", label: "I paid a loan", icon: Landmark, hint: "Housing, ASBF, personal, SLoan…" },
];

export default function NewTransaction() {
  const [kind, setKind] = useState<string | null>(null);
  return (
    <>
      <PageHeader title="Add transaction" subtitle={kind ? CHOICES.find((c) => c.kind === kind)?.label : "What happened?"} />
      {!kind ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {CHOICES.map(({ kind: k, label, icon: Icon, hint }) => (
            <button key={k} onClick={() => setKind(k)} className="flex items-start gap-3 rounded-xl border border-line bg-surface p-4 text-left hover:border-brand">
              <span className="rounded-lg bg-brand-soft p-2 text-brand">
                <Icon size={20} />
              </span>
              <span>
                <span className="block font-semibold">{label}</span>
                <span className="text-sm text-muted">{hint}</span>
              </span>
            </button>
          ))}
        </div>
      ) : (
        <TxForm kind={kind} onBack={() => setKind(null)} />
      )}
    </>
  );
}

function TxForm({ kind, onBack }: { kind: string; onBack: () => void }) {
  const router = useRouter();
  const accounts = useAccounts();
  const acc = accounts.data;
  const [f, setF] = useState<Record<string, any>>({ date: todayISO(), amount: "", others: [{ name: "", amount: "" }], split_known: false });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: string) => (v: any) => setF((x) => ({ ...x, [k]: v }));
  const people = useApiPeople(kind === "reimbursement_received");
  const name = (id: string) => acc?.find((a) => a.id === id)?.nickname ?? "…";

  function preview(): string {
    const a = rm(f.amount || "0");
    switch (kind) {
      case "spend":
        return `Your spending +${a}. ${name(f.from_account_id)} ${acc?.find((x) => x.id === f.from_account_id)?.kind === "credit_card" ? "owed" : "balance"} changes by ${a}.`;
      case "transfer":
        return `No spending. ${name(f.from_account_id)} −${a}, ${name(f.to_account_id)} +${a}.`;
      case "ewallet_reload":
        return `Your spending: RM0.00. ${name(f.to_account_id)} +${a}. ${name(f.from_account_id)} ${acc?.find((x) => x.id === f.from_account_id)?.kind === "credit_card" ? "owed" : ""} +${a}.`;
      case "card_repayment":
        return `No spending. ${name(f.to_account_id)} owed −${a}. ${name(f.from_account_id)} −${a}.`;
      case "shared_purchase":
        return `Total paid ${a}. Your spending: ${rm(f.my_share || "0")}. The rest is recorded as owed to you.`;
      case "reimbursement_received":
        return `Not income. ${name(f.to_account_id)} +${a}; what they owe you goes down.`;
      case "money_received_unknown":
        return `${name(f.to_account_id)} +${a}, set aside until you say what it is. Not counted as spendable or income.`;
      case "loan_repayment":
        return f.split_known
          ? `Remaining loan balance −${rm(f.principal || "0")}; interest/profit ${rm(f.interest || "0")}.`
          : `${a} recorded as paid. Your verified loan balance won't change until you add the lender's breakdown.`;
      default:
        return `${name(f.to_account_id)} +${a}.`;
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    const body: any = { kind, date: f.date, amount: f.amount, description: f.description || undefined };
    if (["spend", "transfer", "ewallet_reload", "card_repayment", "shared_purchase", "loan_repayment"].includes(kind)) body.from_account_id = f.from_account_id;
    if (["transfer", "ewallet_reload", "card_repayment", "reimbursement_received", "money_received_unknown", "income_other", "loan_repayment"].includes(kind))
      body.to_account_id = f.to_account_id;
    if (kind === "spend" || kind === "shared_purchase") {
      body.category_code = f.category_code;
      body.merchant = f.merchant || undefined;
    }
    if (kind === "shared_purchase") {
      body.my_share = f.my_share || "0.00";
      body.others = f.others.filter((o: any) => o.name && o.amount);
    }
    if (kind === "ewallet_reload" && f.fee) body.fee = f.fee;
    if (kind === "reimbursement_received") body.counterparty_id = f.counterparty_id;
    if (kind === "money_received_unknown") body.from_name = f.from_name || undefined;
    if (kind === "income_other") body.income_code = f.income_code || "4290";
    if (kind === "loan_repayment" && f.split_known) body.split = { principal: f.principal || undefined, interest_profit: f.interest || undefined };
    try {
      await api("/transactions", { method: "POST", body, idempotent: true });
      router.push("/transactions?saved=1");
    } catch (e2) {
      const p = (e2 as ApiError).problem;
      setErr(p.errors?.length ? p.errors.map((x) => `${x.field}: ${x.message}`).join(" · ") : p.detail);
    } finally {
      setBusy(false);
    }
  }

  const fromKinds: Record<string, string[]> = {
    spend: ["bank", "cash", "ewallet", "credit_card"],
    transfer: ["bank", "cash", "ewallet"],
    ewallet_reload: ["credit_card", "bank", "cash"],
    card_repayment: ["bank", "cash", "ewallet"],
    shared_purchase: ["bank", "cash", "ewallet", "credit_card"],
    loan_repayment: ["bank", "cash", "ewallet"],
  };
  const toKinds: Record<string, string[]> = {
    transfer: ["bank", "cash", "ewallet"],
    ewallet_reload: ["ewallet"],
    card_repayment: ["credit_card"],
    reimbursement_received: ["bank", "cash", "ewallet"],
    money_received_unknown: ["bank", "cash", "ewallet"],
    income_other: ["bank", "cash", "ewallet"],
    loan_repayment: ["loan"],
  };
  const fromLabel: Record<string, string> = {
    ewallet_reload: "Topped up from",
    card_repayment: "Paid from",
    loan_repayment: "Paid from",
    transfer: "From",
    spend: "Paid with",
    shared_purchase: "Paid with",
  };
  const toLabel: Record<string, string> = {
    ewallet_reload: "eWallet",
    card_repayment: "Card",
    loan_repayment: "Loan",
    transfer: "To",
  };

  return (
    <form onSubmit={submit} className="grid gap-4 lg:grid-cols-[1fr_320px]">
      <Card>
        <button type="button" onClick={onBack} className="mb-4 inline-flex items-center gap-1 text-sm text-muted hover:text-ink">
          <ArrowLeft size={16} /> Change type
        </button>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Date">
            <Input type="date" value={f.date} onChange={(e) => set("date")(e.target.value)} required />
          </Field>
          <Field label={kind === "shared_purchase" ? "Total paid" : "Amount"}>
            <MoneyInput value={f.amount} onChange={set("amount")} required />
          </Field>
          {fromKinds[kind] && (
            <Field label={fromLabel[kind] ?? "From"}>
              <AccountSelect accounts={acc} kinds={fromKinds[kind]} value={f.from_account_id || ""} onChange={set("from_account_id")} />
            </Field>
          )}
          {toKinds[kind] && (
            <Field label={toLabel[kind] ?? "Received in"}>
              <AccountSelect accounts={acc} kinds={toKinds[kind]} value={f.to_account_id || ""} onChange={set("to_account_id")} />
            </Field>
          )}
          {(kind === "spend" || kind === "shared_purchase") && (
            <>
              <Field label="Category">
                <CategorySelect value={f.category_code || ""} onChange={set("category_code")} />
              </Field>
              <Field label="Shop / merchant">
                <Input value={f.merchant || ""} onChange={(e) => set("merchant")(e.target.value)} placeholder="e.g. ZUS Coffee" />
              </Field>
            </>
          )}
          {kind === "ewallet_reload" && (
            <Field label="Top-up fee (if any)">
              <MoneyInput value={f.fee || ""} onChange={set("fee")} />
            </Field>
          )}
          {kind === "money_received_unknown" && (
            <Field label="From (optional)">
              <Input value={f.from_name || ""} onChange={(e) => set("from_name")(e.target.value)} placeholder="e.g. Father" />
            </Field>
          )}
          {kind === "reimbursement_received" && (
            <Field label="Who paid you back?">
              <select className="h-10 w-full rounded-lg border border-line bg-surface px-3 text-sm" value={f.counterparty_id || ""} onChange={(e) => set("counterparty_id")(e.target.value)}>
                <option value="">Choose person</option>
                {people.map((p: any) => (
                  <option key={p.counterparty_id} value={p.counterparty_id}>
                    {p.name} — still owes {rm(p.outstanding)}
                  </option>
                ))}
              </select>
            </Field>
          )}
          {kind === "income_other" && (
            <Field label="Type">
              <select className="h-10 w-full rounded-lg border border-line bg-surface px-3 text-sm" value={f.income_code || "4290"} onChange={(e) => set("income_code")(e.target.value)}>
                <option value="4210">Freelance / side income</option>
                <option value="4220">Rental income</option>
                <option value="4310">Interest / hibah / profit</option>
                <option value="4320">Dividends / distributions</option>
                <option value="4400">Gift</option>
                <option value="4290">Other income</option>
              </select>
            </Field>
          )}
          <Field label="Note (optional)">
            <Input value={f.description || ""} onChange={(e) => set("description")(e.target.value)} />
          </Field>
        </div>

        {kind === "shared_purchase" && (
          <div className="mt-5 space-y-3">
            <Field label="Your share" hint="What you consumed yourself">
              <MoneyInput value={f.my_share || ""} onChange={set("my_share")} />
            </Field>
            <p className="text-sm font-medium">Others' shares</p>
            {f.others.map((o: any, i: number) => (
              <div key={i} className="grid grid-cols-[1fr_140px] gap-2">
                <Input placeholder="Name" value={o.name} onChange={(e) => set("others")(f.others.map((x: any, j: number) => (j === i ? { ...x, name: e.target.value } : x)))} />
                <MoneyInput value={o.amount} onChange={(v) => set("others")(f.others.map((x: any, j: number) => (j === i ? { ...x, amount: v } : x)))} />
              </div>
            ))}
            <Button type="button" variant="secondary" size="sm" onClick={() => set("others")([...f.others, { name: "", amount: "" }])}>
              Add person
            </Button>
          </div>
        )}

        {kind === "loan_repayment" && (
          <div className="mt-5 space-y-3">
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={f.split_known} onChange={(e) => set("split_known")(e.target.checked)} />I know the principal / interest split (from the lender)
            </label>
            {f.split_known ? (
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Principal">
                  <MoneyInput value={f.principal || ""} onChange={set("principal")} />
                </Field>
                <Field label="Interest / profit">
                  <MoneyInput value={f.interest || ""} onChange={set("interest")} />
                </Field>
              </div>
            ) : (
              <Alert tone="info">No problem — it'll wait as "payment waiting for split". Your verified loan balance only changes once you add the breakdown.</Alert>
            )}
          </div>
        )}
        {err && (
          <div className="mt-4">
            <Alert tone="danger">{err}</Alert>
          </div>
        )}
      </Card>

      <div className="space-y-3">
        <Card title="What this does">
          <p className="text-sm">{preview()}</p>
        </Card>
        <Button type="submit" disabled={busy || !f.amount} className="w-full">
          {busy ? "Saving…" : "Save"}
        </Button>
        <Link href="/transactions" className="block text-center text-sm text-muted">
          Cancel
        </Link>
      </div>
    </form>
  );
}

function useApiPeople(enabled: boolean) {
  const [list, setList] = useState<any[]>([]);
  const [loaded, setLoaded] = useState(false);
  if (enabled && !loaded) {
    setLoaded(true);
    api("/reimbursements").then((d) => setList(d.people.filter((p: any) => p.outstanding !== "0.00")));
  }
  return list;
}
