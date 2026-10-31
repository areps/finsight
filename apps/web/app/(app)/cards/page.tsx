"use client";

import { useState } from "react";
import { AccountSelect, useAccounts } from "@/components/pickers";
import { Alert, Badge, Button, Card, Empty, Field, Input, Modal, Money, MoneyInput, PageHeader, Row } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";
import { isZero, shortDate, todayISO } from "@/lib/format";

export default function Cards() {
  const cards = useApi<any[]>("/cards");
  const accounts = useAccounts();
  const [modal, setModal] = useState<{ type: "cycle" | "planned" | "bank"; card: any } | null>(null);
  return (
    <>
      <PageHeader title="Credit cards" subtitle="What you owe, what's due and what you plan to pay — kept separate." />
      {cards.data && cards.data.length === 0 && <Empty title="No credit cards yet">Add a card under Accounts.</Empty>}
      <div className="space-y-5">
        {(cards.data ?? []).map((c) => {
          const cy = c.latest_cycle;
          return (
            <Card
              key={c.id}
              title={
                <span className="text-base text-ink">
                  {c.nickname} {c.masked_number && <span className="text-muted">••{c.masked_number}</span>}
                </span>
              }
              action={
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" variant="secondary" onClick={() => setModal({ type: "bank", card: c })}>
                    Bank says…
                  </Button>
                  <Button size="sm" onClick={() => setModal({ type: "cycle", card: c })}>
                    Add statement
                  </Button>
                </div>
              }
            >
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                <Tile label="Owed now (Finsight)" value={c.ledger_current_outstanding} />
                <Tile
                  label="Bank says"
                  value={c.bank_reported_outstanding?.amount}
                  hint={
                    c.bank_reported_outstanding
                      ? `${shortDate(c.bank_reported_outstanding.as_of)}${!isZero(c.bank_reported_outstanding.difference_vs_ledger) ? ` · differs by RM${c.bank_reported_outstanding.difference_vs_ledger}` : ""}`
                      : "Not entered"
                  }
                />
                <Tile label="Last statement balance" value={cy?.statement_balance} hint={cy ? shortDate(cy.statement_date) : "No statement yet"} />
                <Tile label="Minimum due" value={cy?.minimum_due} hint={cy ? "from your statement" : undefined} />
                <Tile label="Still to pay this statement" value={cy?.remaining_due} strong />
                <Tile label="Still to pay for minimum" value={cy?.remaining_minimum_due} />
                <Tile
                  label="Planned payments"
                  value={cy?.planned_total}
                  hint={cy && !isZero(cy.planned_shortfall_vs_minimum) ? `RM${cy.planned_shortfall_vs_minimum} short of the minimum` : undefined}
                />
                <Tile
                  label="Due"
                  text={cy ? (cy.days_to_due >= 0 ? `in ${cy.days_to_due} days` : `${-cy.days_to_due} days ago`) : "—"}
                  hint={cy ? shortDate(cy.due_date) : undefined}
                />
              </div>
              {c.credit_limit && (
                <div className="mt-4">
                  <div className="flex justify-between text-xs text-muted">
                    <span>Utilisation {c.utilisation_pct}%</span>
                    <span>
                      Limit <Money value={c.credit_limit} />
                    </span>
                  </div>
                  <div className="mt-1 h-2 rounded-full bg-surface-2">
                    <div className="h-2 rounded-full bg-brand" style={{ width: `${Math.min(100, Number(c.utilisation_pct || 0))}%` }} />
                  </div>
                </div>
              )}
              {!isZero(c.unallocated_credit) && (
                <p className="mt-3 text-xs text-muted">
                  <Money value={c.unallocated_credit} /> paid that isn't on a statement yet — credit towards your next statement.
                </p>
              )}
              {cy && (
                <div className="mt-4 flex flex-wrap items-center gap-2">
                  <Button size="sm" variant="secondary" onClick={() => setModal({ type: "planned", card: c })}>
                    Plan a payment
                  </Button>
                  {cy.planned_payments.map((p: any) => (
                    <span key={p.id} className="inline-flex items-center gap-1 rounded-full bg-surface-2 px-2 py-1 text-xs">
                      <Money value={p.amount} /> on {shortDate(p.planned_date)}
                      <button
                        aria-label="Cancel plan"
                        className="text-muted hover:text-danger"
                        onClick={async () => {
                          await api(`/cards/${c.id}/planned-payments/${p.id}`, { method: "DELETE" });
                          cards.reload();
                        }}
                      >
                        ×
                      </button>
                    </span>
                  ))}
                </div>
              )}
              {c.cycles.length > 1 && (
                <details className="mt-4">
                  <summary className="cursor-pointer text-sm text-muted">Statement history ({c.cycles.length})</summary>
                  <table className="mt-2 w-full text-sm">
                    <thead className="text-xs text-muted">
                      <tr>
                        <th className="py-1 text-left font-medium">Statement</th>
                        <th className="text-right font-medium">Balance</th>
                        <th className="text-right font-medium">Minimum</th>
                        <th className="text-right font-medium">Paid</th>
                        <th className="text-right font-medium">Left</th>
                      </tr>
                    </thead>
                    <tbody className="num">
                      {c.cycles.map((h: any) => (
                        <tr key={h.id} className="border-t border-line">
                          <td className="py-1.5">
                            {shortDate(h.statement_date)} {h.verified && <Badge tone="brand">verified</Badge>}
                          </td>
                          <td className="text-right"><Money value={h.statement_balance} /></td>
                          <td className="text-right"><Money value={h.minimum_due} /></td>
                          <td className="text-right"><Money value={h.payments_allocated} /></td>
                          <td className="text-right"><Money value={h.remaining_due} /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </details>
              )}
            </Card>
          );
        })}
      </div>
      <Modal open={!!modal} onClose={() => setModal(null)} title={modal?.type === "cycle" ? "Add statement" : modal?.type === "planned" ? "Plan a payment" : "What the bank app says"}>
        {modal?.type === "cycle" && <CycleForm card={modal.card} onDone={() => { setModal(null); cards.reload(); }} />}
        {modal?.type === "planned" && <PlannedForm card={modal.card} accounts={accounts.data} onDone={() => { setModal(null); cards.reload(); }} />}
        {modal?.type === "bank" && <BankForm card={modal.card} onDone={() => { setModal(null); cards.reload(); }} />}
      </Modal>
    </>
  );
}

function Tile({ label, value, text, hint, strong }: { label: string; value?: string | null; text?: string; hint?: string; strong?: boolean }) {
  return (
    <div className="rounded-lg bg-surface-2 p-3">
      <div className="text-xs text-muted">{label}</div>
      <div className={`mt-0.5 num ${strong ? "text-lg font-bold" : "font-semibold"}`}>{text ?? <Money value={value} />}</div>
      {hint && <div className="mt-0.5 text-[11px] text-muted">{hint}</div>}
    </div>
  );
}

function useSubmit(fn: () => Promise<void>) {
  const [err, setErr] = useState<string | null>(null);
  return {
    err,
    run: async () => {
      try {
        setErr(null);
        await fn();
      } catch (e) {
        const p = (e as ApiError).problem;
        setErr(p.errors?.length ? p.errors.map((x) => x.message).join(" · ") : p.detail);
      }
    },
  };
}

function CycleForm({ card, onDone }: { card: any; onDone: () => void }) {
  const [f, setF] = useState<any>({ statement_date: todayISO(), due_date: "", statement_balance: "", minimum_due: "", previous_balance: "" });
  const s = useSubmit(async () => {
    await api(`/cards/${card.id}/cycles`, { method: "POST", body: { ...f, previous_balance: f.previous_balance || undefined } });
    onDone();
  });
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3">
        <Field label="Statement date">
          <Input type="date" value={f.statement_date} onChange={(e) => setF({ ...f, statement_date: e.target.value })} />
        </Field>
        <Field label="Payment due date">
          <Input type="date" value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} />
        </Field>
        <Field label="Statement balance">
          <MoneyInput value={f.statement_balance} onChange={(v) => setF({ ...f, statement_balance: v })} />
        </Field>
        <Field label="Minimum payment" hint="Exactly as printed on the statement">
          <MoneyInput value={f.minimum_due} onChange={(v) => setF({ ...f, minimum_due: v })} />
        </Field>
        <Field label="Previous balance (optional)">
          <MoneyInput value={f.previous_balance} onChange={(v) => setF({ ...f, previous_balance: v })} />
        </Field>
      </div>
      {s.err && <Alert tone="danger">{s.err}</Alert>}
      <Button className="w-full" onClick={s.run}>
        Save statement
      </Button>
    </div>
  );
}

function PlannedForm({ card, accounts, onDone }: { card: any; accounts: any; onDone: () => void }) {
  const [f, setF] = useState<any>({ amount: card.latest_cycle?.remaining_due || "", planned_date: todayISO() });
  const s = useSubmit(async () => {
    await api(`/cards/${card.id}/cycles/${card.latest_cycle.id}/planned-payments`, { method: "POST", body: { ...f, from_account_id: f.from_account_id || undefined } });
    onDone();
  });
  return (
    <div className="space-y-3">
      <Row label="Still to pay this statement" value={<Money value={card.latest_cycle?.remaining_due} />} />
      <Row label="Still to pay for minimum" value={<Money value={card.latest_cycle?.remaining_minimum_due} />} />
      <Field label="Amount">
        <MoneyInput value={f.amount} onChange={(v) => setF({ ...f, amount: v })} />
      </Field>
      <Field label="When">
        <Input type="date" value={f.planned_date} onChange={(e) => setF({ ...f, planned_date: e.target.value })} />
      </Field>
      <Field label="From">
        <AccountSelect accounts={accounts} kinds={["bank", "cash", "ewallet"]} value={f.from_account_id || ""} onChange={(v) => setF({ ...f, from_account_id: v })} />
      </Field>
      <p className="text-xs text-muted">A plan isn't a payment. Record the payment with "I paid my credit card" when you actually pay.</p>
      {s.err && <Alert tone="danger">{s.err}</Alert>}
      <Button className="w-full" onClick={s.run}>
        Save plan
      </Button>
    </div>
  );
}

function BankForm({ card, onDone }: { card: any; onDone: () => void }) {
  const [f, setF] = useState<any>({ amount: "", as_of: todayISO() });
  const s = useSubmit(async () => {
    await api(`/cards/${card.id}/issuer-outstanding`, { method: "POST", body: f });
    onDone();
  });
  return (
    <div className="space-y-3">
      <Field label="Current outstanding shown in your bank app">
        <MoneyInput value={f.amount} onChange={(v) => setF({ ...f, amount: v })} />
      </Field>
      <Field label="As of">
        <Input type="date" value={f.as_of} onChange={(e) => setF({ ...f, as_of: e.target.value })} />
      </Field>
      <p className="text-xs text-muted">Finsight compares this with what you've recorded and shows any difference. It never changes your records automatically.</p>
      {s.err && <Alert tone="danger">{s.err}</Alert>}
      <Button className="w-full" onClick={s.run}>
        Save
      </Button>
    </div>
  );
}
