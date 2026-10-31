"use client";

import { useState } from "react";
import { Alert, Badge, Button, Card, Empty, Field, Input, Modal, Money, MoneyInput, PageHeader, Row, Select } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";
import { isZero, rm, shortDate, todayISO } from "@/lib/format";

const TYPE: Record<string, string> = {
  housing: "Housing loan",
  asbf: "ASB financing",
  personal: "Personal loan",
  hire_purchase: "Hire purchase",
  ptptn: "PTPTN",
  non_bank: "Non-bank loan",
  family: "Family / personal loan",
};

export default function Loans() {
  const loans = useApi<any[]>("/loans");
  const [modal, setModal] = useState<{ type: "split" | "accrue" | "reported"; loan: any } | null>(null);
  return (
    <>
      <PageHeader title="Loans & financing" subtitle="Remaining balances, payments waiting for a breakdown, and what your lender says." />
      {loans.data && loans.data.length === 0 && <Empty title="No loans recorded">Add a housing loan, ASBF or other financing under Accounts.</Empty>}
      <div className="grid gap-4 lg:grid-cols-2">
        {(loans.data ?? []).map((l) => (
          <Card
            key={l.id}
            title={
              <span className="text-base text-ink">
                {l.nickname} <span className="text-xs text-muted">{TYPE[l.loan_type] ?? ""}</span> {l.is_islamic && <Badge tone="info">Islamic</Badge>}
              </span>
            }
            action={l.provisional ? <Badge tone="warn">Provisional</Badge> : undefined}
          >
            <Row label="Remaining loan balance (verified)" value={<Money value={l.verified_principal} className="text-lg font-bold" />} />
            {!isZero(l.accrued_due) && <Row label={`${l.wording === "profit" ? "Profit" : "Interest"} due`} value={<Money value={l.accrued_due} />} />}
            {l.provisional && (
              <div className="my-3 rounded-lg bg-warn-soft p-3 text-sm text-warn">
                <p className="font-semibold">{rm(l.awaiting_allocation)} payment waiting for split</p>
                <p className="mt-0.5">
                  Remaining balance is between {rm(l.remaining_balance_range[0])} and {rm(l.remaining_balance_range[1])} until you add the lender's breakdown.
                </p>
                <Button size="sm" className="mt-2" onClick={() => setModal({ type: "split", loan: l })}>
                  Add breakdown
                </Button>
              </div>
            )}
            {Object.entries(l.reported).map(([k, v]: any) => (
              <Row key={k} label={`${k.replaceAll("_", " ")} (${shortDate(v.as_of)})`} value={<Money value={v.amount} />} />
            ))}
            {l.gaps.map((g: any) => (
              <Alert key={g.kind} tone="info">
                Lender says {rm(g.lender)}, Finsight has {rm(g.finsight)} — difference {rm(g.difference)}. Nothing is adjusted automatically.
              </Alert>
            ))}
            <div className="mt-3 flex flex-wrap gap-2">
              <Button size="sm" variant="secondary" onClick={() => setModal({ type: "reported", loan: l })}>
                Lender says…
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setModal({ type: "accrue", loan: l })}>
                Record {l.wording} charged
              </Button>
            </div>
          </Card>
        ))}
      </div>
      <Modal open={!!modal} onClose={() => setModal(null)} title={modal?.type === "split" ? "Add the lender's breakdown" : modal?.type === "accrue" ? "Interest / profit charged" : "What the lender says"}>
        {modal && <LoanForm modal={modal} onDone={() => { setModal(null); loans.reload(); }} />}
      </Modal>
    </>
  );
}

function LoanForm({ modal, onDone }: { modal: { type: string; loan: any }; onDone: () => void }) {
  const l = modal.loan;
  const [f, setF] = useState<any>({ date: todayISO(), kind: "lender_outstanding" });
  const [err, setErr] = useState<string | null>(null);
  async function submit() {
    try {
      if (modal.type === "split")
        await api(`/loans/${l.id}/allocations`, {
          method: "POST",
          body: { date: f.date, split: { principal: f.principal || undefined, interest_profit: f.interest || undefined, accrued: f.accrued || undefined, fees: f.fees || undefined } },
        });
      else if (modal.type === "accrue") await api(`/loans/${l.id}/accruals`, { method: "POST", body: { date: f.date, amount: f.amount } });
      else await api(`/accounts/${l.id}/reported-figures`, { method: "POST", body: { kind: f.kind, amount: f.amount, as_of: f.date } });
      onDone();
    } catch (e) {
      setErr((e as ApiError).problem.detail);
    }
  }
  return (
    <div className="space-y-3">
      {modal.type === "split" && (
        <>
          <Row label="Waiting for split" value={<Money value={l.awaiting_allocation} />} />
          <div className="grid grid-cols-2 gap-3">
            <Field label="Principal">
              <MoneyInput value={f.principal || ""} onChange={(v) => setF({ ...f, principal: v })} />
            </Field>
            <Field label={l.wording === "profit" ? "Profit" : "Interest"}>
              <MoneyInput value={f.interest || ""} onChange={(v) => setF({ ...f, interest: v })} />
            </Field>
            {!isZero(l.accrued_due) && (
              <Field label={`Pays ${l.wording} already due`}>
                <MoneyInput value={f.accrued || ""} onChange={(v) => setF({ ...f, accrued: v })} />
              </Field>
            )}
            <Field label="Fees">
              <MoneyInput value={f.fees || ""} onChange={(v) => setF({ ...f, fees: v })} />
            </Field>
          </div>
          <p className="text-xs text-muted">Your bank payment stays exactly as recorded — this only splits it.</p>
        </>
      )}
      {modal.type === "accrue" && (
        <Field label="Amount charged">
          <MoneyInput value={f.amount || ""} onChange={(v) => setF({ ...f, amount: v })} />
        </Field>
      )}
      {modal.type === "reported" && (
        <>
          <Field label="Figure">
            <Select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
              <option value="lender_outstanding">Outstanding balance</option>
              <option value="settlement_quote">Settlement quote</option>
              <option value="contractual_obligation">Total contractual amount / selling price</option>
              <option value="unbilled_charges">Unbilled charges</option>
            </Select>
          </Field>
          <Field label="Amount">
            <MoneyInput value={f.amount || ""} onChange={(v) => setF({ ...f, amount: v })} />
          </Field>
        </>
      )}
      <Field label="Date">
        <Input type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} />
      </Field>
      {err && <Alert tone="danger">{err}</Alert>}
      <Button className="w-full" onClick={submit}>
        Save
      </Button>
    </div>
  );
}
