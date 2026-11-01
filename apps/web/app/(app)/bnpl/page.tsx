"use client";

import { useState } from "react";
import { AccountSelect, useAccounts } from "@/components/pickers";
import { Alert, Badge, Button, Card, Empty, Field, Input, Modal, Money, MoneyInput, PageHeader, Row, Select, Stat } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";
import { shortDate, todayISO } from "@/lib/format";

export default function Bnpl() {
  const data = useApi<any>("/bnpl");
  const accounts = useAccounts();
  const [open, setOpen] = useState(false);
  const [pay, setPay] = useState<any>(null);
  return (
    <>
      <PageHeader
        title="Buy now, pay later"
        subtitle="SPayLater, TikTok PayLater, Atome, Grab PayLater and others. The purchase is counted once; paying instalments just repays what you owe."
        action={<Button onClick={() => setOpen(true)}>Add a purchase</Button>}
      />
      {data.data && (
        <div className="mb-5 grid gap-3 sm:grid-cols-3">
          <Stat label="Owed to BNPL providers" value={data.data.outstanding} />
          <Stat label="Still scheduled" value={data.data.remaining_scheduled} />
          <Stat label="Overdue" value={data.data.overdue} />
        </div>
      )}
      {data.data && data.data.plans.length === 0 && <Empty title="No BNPL purchases">Add a BNPL account under Accounts first, then record a purchase here.</Empty>}
      <div className="grid gap-4 lg:grid-cols-2">
        {(data.data?.plans ?? []).map((p: any) => (
          <Card key={p.id} title={<span className="text-base text-ink">{p.provider}{p.merchant ? ` · ${p.merchant}` : ""}</span>} action={<Badge tone={p.status === "completed" ? "brand" : "info"}>{p.status}</Badge>}>
            <Row label="Purchase" value={<><Money value={p.purchase_amount} /> on {shortDate(p.purchase_date)}</>} />
            <Row label="Down payment" value={<Money value={p.down_payment} />} />
            <Row label="Fees" value={<Money value={p.fees} />} />
            <Row label="Paid so far" value={<Money value={p.paid} />} />
            <Row label="Remaining" value={<Money value={p.remaining} />} strong />
            <ul className="mt-3 space-y-1 text-sm">
              {p.instalments.map((i: any) => (
                <li key={i.id} className="flex items-center justify-between gap-2">
                  <span>
                    #{i.no} · {shortDate(i.due_date)} {i.overdue && <Badge tone="danger">overdue</Badge>}
                  </span>
                  <span className="flex items-center gap-2">
                    <Money value={i.amount} />
                    {i.status === "due" ? (
                      <Button size="sm" variant="secondary" onClick={() => setPay(i)}>
                        Pay
                      </Button>
                    ) : (
                      <Badge tone={i.paid_via === "card" ? "info" : "brand"}>{i.paid_via === "card" ? "paid by card" : "paid"}</Badge>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          </Card>
        ))}
      </div>
      <Modal open={open} onClose={() => setOpen(false)} title="Add a BNPL purchase" wide>
        <PurchaseForm accounts={accounts.data} onDone={() => { setOpen(false); data.reload(); }} />
      </Modal>
      <Modal open={!!pay} onClose={() => setPay(null)} title="Pay an instalment">
        {pay && <PayForm inst={pay} accounts={accounts.data} onDone={() => { setPay(null); data.reload(); }} />}
      </Modal>
    </>
  );
}

function PurchaseForm({ accounts, onDone }: { accounts: any; onDone: () => void }) {
  const [f, setF] = useState<any>({ provider: "", purchase_date: todayISO(), purchase_amount: "", down_payment: "", fee_total: "", count: "3", first_due_date: todayISO(), cadence: "monthly", merchant: "" });
  const [err, setErr] = useState<string | null>(null);
  async function save() {
    try {
      await api("/bnpl", {
        method: "POST",
        body: {
          account_id: f.account_id,
          provider: f.provider || "BNPL",
          purchase_date: f.purchase_date,
          purchase_amount: f.purchase_amount,
          down_payment: f.down_payment || "0.00",
          down_payment_from_id: f.down_from || undefined,
          fee_total: f.fee_total || "0.00",
          count: Number(f.count),
          first_due_date: f.first_due_date,
          cadence: f.cadence,
          merchant: f.merchant || undefined,
        },
      });
      onDone();
    } catch (e) {
      const p = (e as ApiError).problem;
      setErr(p.errors?.length ? p.errors.map((x) => x.message).join(" · ") : p.detail);
    }
  }
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3">
        <Field label="BNPL account">
          <AccountSelect accounts={accounts} kinds={["bnpl"]} value={f.account_id || ""} onChange={(v) => setF({ ...f, account_id: v })} />
        </Field>
        <Field label="Provider name">
          <Input value={f.provider} onChange={(e) => setF({ ...f, provider: e.target.value })} />
        </Field>
        <Field label="Merchant">
          <Input value={f.merchant} onChange={(e) => setF({ ...f, merchant: e.target.value })} />
        </Field>
        <Field label="Purchase date">
          <Input type="date" value={f.purchase_date} onChange={(e) => setF({ ...f, purchase_date: e.target.value })} />
        </Field>
        <Field label="Full price">
          <MoneyInput value={f.purchase_amount} onChange={(v) => setF({ ...f, purchase_amount: v })} />
        </Field>
        <Field label="Down payment (if any)">
          <MoneyInput value={f.down_payment} onChange={(v) => setF({ ...f, down_payment: v })} />
        </Field>
        {f.down_payment && (
          <Field label="Down payment paid from">
            <AccountSelect accounts={accounts} kinds={["bank", "cash", "ewallet", "credit_card"]} value={f.down_from || ""} onChange={(v) => setF({ ...f, down_from: v })} />
          </Field>
        )}
        <Field label="Fees charged (from your plan)">
          <MoneyInput value={f.fee_total} onChange={(v) => setF({ ...f, fee_total: v })} />
        </Field>
        <Field label="Number of instalments">
          <Input inputMode="numeric" value={f.count} onChange={(e) => setF({ ...f, count: e.target.value.replace(/\D/g, "") })} />
        </Field>
        <Field label="First due date">
          <Input type="date" value={f.first_due_date} onChange={(e) => setF({ ...f, first_due_date: e.target.value })} />
        </Field>
        <Field label="How often">
          <Select value={f.cadence} onChange={(e) => setF({ ...f, cadence: e.target.value })}>
            <option value="weekly">Weekly</option>
            <option value="fortnightly">Every two weeks</option>
            <option value="monthly">Monthly</option>
          </Select>
        </Field>
      </div>
      <p className="text-xs text-muted">Fees are read from your own plan or statement; Finsight doesn't assume any provider fee.</p>
      {err && <Alert tone="danger">{err}</Alert>}
      <Button className="w-full" onClick={save}>
        Save purchase
      </Button>
    </div>
  );
}

function PayForm({ inst, accounts, onDone }: { inst: any; accounts: any; onDone: () => void }) {
  const [from, setFrom] = useState("");
  const [err, setErr] = useState<string | null>(null);
  return (
    <div className="space-y-3">
      <Row label={`Instalment #${inst.no}`} value={<Money value={inst.amount} />} />
      <Field label="Paid from">
        <AccountSelect accounts={accounts} kinds={["bank", "cash", "ewallet", "credit_card"]} value={from} onChange={setFrom} />
      </Field>
      <p className="text-xs text-muted">If this was charged to a credit card, choose the card: your BNPL debt shrinks, the card debt grows, and nothing is counted as spending again.</p>
      {err && <Alert tone="danger">{err}</Alert>}
      <Button
        className="w-full"
        onClick={async () => {
          try {
            await api(`/bnpl/instalments/${inst.id}/pay`, { method: "POST", body: { from_account_id: from } });
            onDone();
          } catch (e) {
            setErr((e as ApiError).problem.detail);
          }
        }}
      >
        Record payment
      </Button>
    </div>
  );
}
