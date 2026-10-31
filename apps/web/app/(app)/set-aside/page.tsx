"use client";

import { useState } from "react";
import { AccountSelect, CategorySelect, useAccounts } from "@/components/pickers";
import { Alert, Badge, Button, Card, Empty, Field, Input, Modal, Money, MoneyInput, PageHeader, Row, Select } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";
import { rm, todayISO } from "@/lib/format";

const AS = [
  ["held_for_others", "I'm holding it for someone", "Not your money — e.g. Father's money for the lawyer"],
  ["owned_gift_earmarked", "A gift to me, for a purpose", "Your money, kept aside for that purpose"],
  ["owned_gift_free", "A gift to me, free to use", "Your money, spendable"],
  ["income", "My income", "e.g. side income"],
  ["loan", "A loan to me", "You'll owe it back"],
  ["reimbursement", "Someone paying me back", "Clears what they owe you"],
];

export default function SetAside() {
  const funds = useApi<any[]>("/funds");
  const accounts = useAccounts();
  const [classify, setClassify] = useState<any>(null);
  const [spend, setSpend] = useState<any>(null);
  const [earmark, setEarmark] = useState(false);
  const all = funds.data ?? [];
  const groups = [
    ["unresolved", "Not sure whose money this is", "Counted in your bank balance, but not as spendable — and your net worth is shown as provisional until you decide."],
    ["held_for_others", "Holding for someone", "Someone else's money in your account. Not yours, not spendable."],
    ["owned_earmark", "My money set aside", "Yours, but kept aside for a purpose."],
  ] as const;

  async function quick(path: string, body: any) {
    await api(path, { method: "POST", body });
    funds.reload();
  }

  return (
    <>
      <PageHeader title="Money set aside" subtitle="Money in your accounts that isn't free to spend." action={<Button variant="secondary" onClick={() => setEarmark(true)}>Set aside my money</Button>} />
      {funds.data && all.length === 0 && <Empty title="Nothing set aside">When you receive money you're not sure about, or hold money for someone, it shows up here.</Empty>}
      <div className="space-y-4">
        {groups.map(([kind, title, help]) => {
          const list = all.filter((f) => f.kind === kind);
          if (!list.length) return null;
          return (
            <Card key={kind} title={title}>
              <p className="mb-3 text-xs text-muted">{help}</p>
              <ul className="divide-y divide-line">
                {list.map((f) => (
                  <li key={f.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                    <div>
                      <p className="font-medium">{f.label}</p>
                      <p className="text-xs text-muted">
                        In your accounts: <Money value={f.cash_balance} />
                        {f.pending_outflows?.length > 0 && <> · {f.pending_outflows.length} payment(s) made from it</>}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {kind === "unresolved" && <Button size="sm" onClick={() => setClassify(f)}>What is this?</Button>}
                      <Button size="sm" variant="secondary" onClick={() => setSpend(f)}>
                        {kind === "held_for_others" ? "Spend for them" : "Pay from it"}
                      </Button>
                      {kind === "owned_earmark" && (
                        <Button size="sm" variant="ghost" onClick={() => quick(`/funds/${f.id}/release`, {})}>
                          Release
                        </Button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </Card>
          );
        })}
      </div>
      <Modal open={!!classify} onClose={() => setClassify(null)} title="What is this money?" wide>
        {classify && <ClassifyForm fund={classify} accounts={accounts.data} onDone={() => { setClassify(null); funds.reload(); }} />}
      </Modal>
      <Modal open={!!spend} onClose={() => setSpend(null)} title={spend?.kind === "held_for_others" ? "Spend on their behalf" : "Pay from set-aside money"}>
        {spend && <SpendForm fund={spend} accounts={accounts.data} onDone={() => { setSpend(null); funds.reload(); }} />}
      </Modal>
      <Modal open={earmark} onClose={() => setEarmark(false)} title="Set aside my own money">
        <EarmarkForm accounts={accounts.data} onDone={() => { setEarmark(false); funds.reload(); }} />
      </Modal>
    </>
  );
}

function ClassifyForm({ fund, accounts, onDone }: { fund: any; accounts: any; onDone: () => void }) {
  const [as, setAs] = useState("held_for_others");
  const [amount, setAmount] = useState(fund.cash_balance);
  const [person, setPerson] = useState("");
  const [purpose, setPurpose] = useState("");
  const [loan, setLoan] = useState("");
  const [outflows, setOutflows] = useState<Record<string, { as: string; category_code?: string }>>({});
  const [err, setErr] = useState<string | null>(null);
  async function submit() {
    try {
      await api(`/funds/${fund.id}/classify`, {
        method: "POST",
        body: {
          as,
          amount,
          person: person || undefined,
          purpose_label: purpose || undefined,
          loan_account_id: as === "loan" ? loan : undefined,
          income_code: as === "income" ? "4290" : undefined,
          outflows: Object.entries(outflows).map(([posting_id, v]) => ({ posting_id, ...v })),
          date: todayISO(),
        },
      });
      onDone();
    } catch (e) {
      setErr((e as ApiError).problem.detail);
    }
  }
  return (
    <div className="space-y-4">
      <p className="text-sm">
        <b>{rm(fund.cash_balance)}</b> — {fund.label}. Your bank balance won't change; this only records whose money it is.
      </p>
      <div className="grid gap-2">
        {AS.map(([v, l, h]) => (
          <label key={v} className={`flex cursor-pointer gap-3 rounded-lg border p-3 ${as === v ? "border-brand bg-brand-soft/40" : "border-line"}`}>
            <input type="radio" checked={as === v} onChange={() => setAs(v)} />
            <span>
              <span className="block text-sm font-semibold">{l}</span>
              <span className="text-xs text-muted">{h}</span>
            </span>
          </label>
        ))}
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="How much of it?" hint="Classify part now and the rest later">
          <MoneyInput value={amount} onChange={setAmount} />
        </Field>
        {["held_for_others", "owned_gift_earmarked", "owned_gift_free", "reimbursement"].includes(as) && (
          <Field label="From / for whom">
            <Input value={person} onChange={(e) => setPerson(e.target.value)} placeholder="e.g. Father" />
          </Field>
        )}
        {["held_for_others", "owned_gift_earmarked"].includes(as) && (
          <Field label="Purpose">
            <Input value={purpose} onChange={(e) => setPurpose(e.target.value)} placeholder="e.g. Legal fees for the house" />
          </Field>
        )}
        {as === "loan" && (
          <Field label="Loan account">
            <AccountSelect accounts={accounts} kinds={["loan"]} value={loan} onChange={setLoan} />
          </Field>
        )}
      </div>
      {fund.pending_outflows?.length > 0 && (
        <Card title="Payments already made from this money">
          {fund.pending_outflows.map((o: any) => (
            <div key={o.posting_id} className="mb-2 grid gap-2 sm:grid-cols-[120px_1fr_1fr] sm:items-center">
              <Money value={o.amount} />
              <Select value={outflows[o.posting_id]?.as || ""} onChange={(e) => setOutflows({ ...outflows, [o.posting_id]: { as: e.target.value } })}>
                <option value="">Decide later</option>
                <option value="on_behalf">It was for them</option>
                <option value="my_expense">It was for me</option>
              </Select>
              {outflows[o.posting_id]?.as === "my_expense" && (
                <CategorySelect value={outflows[o.posting_id]?.category_code || ""} onChange={(v) => setOutflows({ ...outflows, [o.posting_id]: { as: "my_expense", category_code: v } })} />
              )}
            </div>
          ))}
        </Card>
      )}
      {err && <Alert tone="danger">{err}</Alert>}
      <Button onClick={submit} className="w-full">
        Save
      </Button>
    </div>
  );
}

function SpendForm({ fund, accounts, onDone }: { fund: any; accounts: any; onDone: () => void }) {
  const [f, setF] = useState<any>({ date: todayISO(), amount: "", description: "" });
  const [err, setErr] = useState<string | null>(null);
  const ids = new Set(fund.accounts.map((a: any) => a.ledger_account_id));
  async function submit() {
    try {
      await api(`/funds/${fund.id}/spend`, { method: "POST", body: { ...f, category_code: f.category_code || undefined } });
      onDone();
    } catch (e) {
      setErr((e as ApiError).problem.detail);
    }
  }
  return (
    <div className="space-y-3">
      <Row label="Available" value={<Money value={fund.cash_balance} />} />
      <Field label="Paid from">
        <AccountSelect accounts={accounts} kinds={["bank", "cash", "ewallet"]} value={f.from_account_id || ""} onChange={(v) => setF({ ...f, from_account_id: v })} />
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Date">
          <Input type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} />
        </Field>
        <Field label="Amount">
          <MoneyInput value={f.amount} onChange={(v) => setF({ ...f, amount: v })} />
        </Field>
      </div>
      <Field label="What for">
        <Input value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} placeholder="e.g. Law firm" />
      </Field>
      {fund.kind === "owned_earmark" && (
        <Field label="Category">
          <CategorySelect value={f.category_code || ""} onChange={(v) => setF({ ...f, category_code: v })} />
        </Field>
      )}
      {fund.kind === "unresolved" && <Alert tone="info">You can decide later whether this payment was for them or for you.</Alert>}
      {err && <Alert tone="danger">{err}</Alert>}
      <Button onClick={submit} className="w-full" disabled={!f.amount || !f.from_account_id || !ids}>
        Save
      </Button>
    </div>
  );
}

function EarmarkForm({ accounts, onDone }: { accounts: any; onDone: () => void }) {
  const [f, setF] = useState<any>({ amount: "", label: "" });
  const [err, setErr] = useState<string | null>(null);
  return (
    <div className="space-y-3">
      <Field label="From account">
        <AccountSelect accounts={accounts} kinds={["bank", "cash", "ewallet"]} value={f.account_id || ""} onChange={(v) => setF({ ...f, account_id: v })} />
      </Field>
      <Field label="Amount">
        <MoneyInput value={f.amount} onChange={(v) => setF({ ...f, amount: v })} />
      </Field>
      <Field label="For">
        <Input value={f.label} onChange={(e) => setF({ ...f, label: e.target.value })} placeholder="e.g. Car insurance renewal" />
      </Field>
      {err && <Alert tone="danger">{err}</Alert>}
      <Button
        className="w-full"
        onClick={async () => {
          try {
            await api("/funds/earmark", { method: "POST", body: f });
            onDone();
          } catch (e) {
            setErr((e as ApiError).problem.detail);
          }
        }}
      >
        Set aside
      </Button>
      <p className="text-xs text-muted">
        <Badge>Note</Badge> The money stays in the same account — it's just no longer counted as spendable.
      </p>
    </div>
  );
}
