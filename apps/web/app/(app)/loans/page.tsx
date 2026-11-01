"use client";

import { useState } from "react";
import { AccountSelect, useAccounts } from "@/components/pickers";
import { Alert, Badge, Button, Card, Empty, Field, Input, Modal, Money, MoneyInput, PageHeader, Row, Select, Stat } from "@/components/ui";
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
  const [modal, setModal] = useState<{ type: "split" | "accrue" | "reported" | "terms" | "disburse" | "ibra" | "value"; loan: any } | null>(null);
  const [rev, setRev] = useState(0);
  return (
    <>
      <PageHeader title="Loans & financing" subtitle="Remaining balances, payments waiting for a breakdown, and what your lender says." />
      <Dashboard key={rev} />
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
            <LoanExtra key={rev} loan={l} open={(type) => setModal({ type, loan: l })} />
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
      <Modal open={!!modal} onClose={() => setModal(null)} title={TITLES[modal?.type ?? "reported"]} wide>
        {modal && <LoanForm modal={modal} onDone={() => { setModal(null); setRev((r) => r + 1); loans.reload(); }} />}
      </Modal>
    </>
  );
}

const TITLES: Record<string, string> = {
  split: "Add the lender's breakdown",
  accrue: "Interest / profit charged",
  reported: "What the lender says",
  terms: "Loan terms",
  disburse: "Money released by the lender",
  ibra: "Ibra' (rebate) from the lender",
  value: "Estimated value of the asset",
};

function Dashboard() {
  const d = useApi<any>("/loans/dashboard");
  const x = d.data;
  if (!x || Number(x.total_outstanding) === 0) return null;
  return (
    <div className="mb-5" data-testid="loans-dashboard">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Total owed on loans" value={x.total_outstanding} hint={x.provisional ? "Provisional: some payments await a breakdown" : undefined} />
        <Stat label="Due in 30 days" value={x.due_30_days} hint={`7 days: RM${x.due_7_days}`} />
        <Stat label="Overdue" value={x.overdue} tone={Number(x.overdue) > 0 ? "warn" : undefined} />
        <Stat label="Future interest/profit (Estimate)" value={x.future_interest_estimate.amount} hint="From contract schedules" />
      </div>
      <p className="mt-2 text-xs text-muted">
        Within 12 months: <Money value={x.short_vs_long_term.within_12_months} /> · later: <Money value={x.short_vs_long_term.after_12_months} /> · secured{" "}
        <Money value={x.secured_vs_unsecured.secured} /> · unsecured <Money value={x.secured_vs_unsecured.unsecured} />. {x.excludes}
      </p>
    </div>
  );
}

function LoanExtra({ loan, open }: { loan: any; open: (t: "terms" | "disburse" | "ibra" | "value") => void }) {
  const d = useApi<any>(`/loans/${loan.id}/detail`);
  const x = d.data;
  if (!x) return null;
  return (
    <div className="mt-3 border-t border-line pt-3 text-sm" data-testid="loan-extra">
      {x.terms ? (
        <>
          <Row label="Lender / contract" value={`${x.terms.lender ?? "—"} · ${x.terms.contract_type}`} />
          {x.terms.instalment_amount && <Row label="Instalment" value={<Money value={x.terms.instalment_amount} />} />}
        </>
      ) : (
        <p className="text-xs text-muted">No contract terms recorded yet.</p>
      )}
      {x.disbursement.approved && (
        <Row label="Approved / released / still to come" value={<><Money value={x.disbursement.approved} /> / <Money value={x.disbursement.disbursed} /> / <Money value={x.disbursement.undisbursed} /></>} />
      )}
      {x.cost && (
        <div className="my-2 rounded-lg bg-surface-2 p-2 text-xs">
          Cash received <Money value={x.cost.cash_received} /> · fees taken upfront <Money value={x.cost.upfront_deductions} />
          {x.cost.effective_annual_rate && <> · effective cost about {x.cost.effective_annual_rate}% a year (Estimate)</>}. Loan money is borrowing, not income.
        </div>
      )}
      {x.schedule.next_due && <Row label="Next instalment" value={<><Money value={x.schedule.next_due.amount} /> on {shortDate(x.schedule.next_due.date)}</>} />}
      {x.schedule.note && <p className="text-xs text-muted">{x.schedule.note}</p>}
      {x.equity && <Row label={`Equity in ${x.equity.asset} (${x.equity.equity_label})`} value={<Money value={x.equity.equity} />} />}
      {x.islamic && (
        <div className="my-2 rounded-lg border border-line p-2" data-testid="islamic-figures">
          <p className="text-xs font-semibold text-muted">Islamic financing — five figures kept apart</p>
          <Row label="Economic principal" value={<Money value={x.islamic.economic_principal} />} />
          <Row label="Profit due and unpaid" value={<Money value={x.islamic.accrued_profit_due} />} />
          <Row label="Counted as your debt" value={<Money value={x.islamic.ledger_liability} />} strong />
          <Row label="Contractual obligation (memo)" value={x.islamic.contractual_obligation ? <Money value={x.islamic.contractual_obligation.amount} /> : "—"} />
          <Row label="Unearned profit (memo)" value={x.islamic.unearned_profit ? <Money value={x.islamic.unearned_profit} /> : "—"} />
          <Row label="Ibra' on settlement (memo)" value={x.islamic.ibra_settlement ? <Money value={x.islamic.ibra_settlement.amount} /> : "—"} />
          <Row label="Lender settlement quote" value={x.islamic.lender_settlement ? <Money value={x.islamic.lender_settlement.amount} /> : "—"} />
          {x.islamic.gap_vs_lender_settlement && (
            <Alert tone="info">
              Quote differs from what Finsight counts by <Money value={x.islamic.gap_vs_lender_settlement.difference} />. {x.islamic.gap_vs_lender_settlement.note}
            </Alert>
          )}
          <p className="mt-1 text-xs text-muted">{x.islamic.treatment}</p>
        </div>
      )}
      <div className="mt-2 flex flex-wrap gap-2">
        <Button size="sm" variant="secondary" onClick={() => open("terms")}>Terms…</Button>
        <Button size="sm" variant="secondary" onClick={() => open("disburse")}>Money released…</Button>
        {loan.is_islamic && <Button size="sm" variant="ghost" onClick={() => open("ibra")}>Ibra'…</Button>}
        {x.equity && <Button size="sm" variant="ghost" onClick={() => open("value")}>Asset value…</Button>}
      </div>
    </div>
  );
}

function LoanForm({ modal, onDone }: { modal: { type: string; loan: any }; onDone: () => void }) {
  const l = modal.loan;
  const [f, setF] = useState<any>({ date: todayISO(), kind: "lender_outstanding" });
  const [err, setErr] = useState<string | null>(null);
  const accts = useAccounts();
  async function submit() {
    try {
      if (modal.type === "split")
        await api(`/loans/${l.id}/allocations`, {
          method: "POST",
          body: { date: f.date, split: { principal: f.principal || undefined, interest_profit: f.interest || undefined, accrued: f.accrued || undefined, fees: f.fees || undefined } },
        });
      else if (modal.type === "accrue") await api(`/loans/${l.id}/accruals`, { method: "POST", body: { date: f.date, amount: f.amount } });
      else if (modal.type === "terms") {
        const body: any = {};
        for (const k of ["lender", "contract_type", "lender_kind", "rate_pct", "tenure_months", "instalment_amount", "approved_amount", "original_principal", "first_due_date"]) if (f[k]) body[k] = k === "tenure_months" ? Number(f[k]) : f[k];
        await api(`/loans/${l.id}/terms`, { method: "PUT", body });
        if (f.build) await api(`/loans/${l.id}/schedule/build`, { method: "POST", body: {} });
      } else if (modal.type === "disburse") await api(`/loans/${l.id}/disbursements`, { method: "POST", body: { date: f.date, principal: f.principal, to_account_id: f.to_account_id, upfront_fees: f.fees || "0.00" } });
      else if (modal.type === "ibra") await api(`/loans/${l.id}/ibra`, { method: "POST", body: { kind: f.ibra_kind || "settlement", amount: f.amount, as_of: f.date } });
      else if (modal.type === "value") {
        const det = await api(`/loans/${l.id}/detail`);
        await api(`/accounts/${det.equity.asset_id}/valuations`, { method: "POST", body: { value: f.amount, as_of: f.date } });
      }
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
      {modal.type === "terms" && <TermsFields f={f} setF={setF} loan={l} />}
      {modal.type === "disburse" && (
        <div className="grid grid-cols-2 gap-3">
          <Field label="Amount released (full principal)">
            <MoneyInput value={f.principal || ""} onChange={(v) => setF({ ...f, principal: v })} />
          </Field>
          <Field label="Fees deducted upfront">
            <MoneyInput value={f.fees || ""} onChange={(v) => setF({ ...f, fees: v })} />
          </Field>
          <Field label="Paid into / paid for">
            <AccountSelect accounts={accts.data} kinds={["bank", "cash", "ewallet", "property"]} value={f.to_account_id || ""} onChange={(v) => setF({ ...f, to_account_id: v })} />
          </Field>
          <p className="col-span-2 text-xs text-muted">You owe the full amount. Fees taken upfront are a financing cost, and the loan money is not income.</p>
        </div>
      )}
      {modal.type === "ibra" && (
        <>
          <Field label="Which ibra'">
            <Select value={f.ibra_kind || "settlement"} onChange={(e) => setF({ ...f, ibra_kind: e.target.value })}>
              <option value="settlement">On settlement</option>
              <option value="monthly">Monthly</option>
            </Select>
          </Field>
          <Field label="Amount">
            <MoneyInput value={f.amount || ""} onChange={(v) => setF({ ...f, amount: v })} />
          </Field>
        </>
      )}
      {modal.type === "value" && (
        <Field label="Estimated value" hint="Always shown as an estimate. It is not cash.">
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

function TermsFields({ f, setF, loan }: { f: any; setF: (v: any) => void; loan: any }) {
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  return (
    <div className="grid grid-cols-2 gap-3">
      <Field label="Lender">
        <Input value={f.lender || ""} onChange={set("lender")} />
      </Field>
      <Field label="Lender type">
        <Select value={f.lender_kind || "bank"} onChange={set("lender_kind")}>
          <option value="bank">Bank</option>
          <option value="non_bank">Non-bank</option>
          <option value="employer">Employer</option>
          <option value="govt">Government (e.g. PTPTN)</option>
          <option value="family">Family / friend</option>
        </Select>
      </Field>
      <Field label="Contract type">
        <Select value={f.contract_type || (loan.is_islamic ? "other" : "conventional")} onChange={set("contract_type")}>
          {loan.is_islamic ? (
            <>
              <option value="bba">BBA</option>
              <option value="murabahah">Murabahah</option>
              <option value="tawarruq">Tawarruq</option>
              <option value="musharakah_mutanaqisah">Musharakah Mutanaqisah</option>
              <option value="ujrah">Ujrah</option>
              <option value="other">Other</option>
            </>
          ) : (
            <option value="conventional">Conventional</option>
          )}
        </Select>
      </Field>
      <Field label={loan.is_islamic ? "Profit rate % a year" : "Interest rate % a year"}>
        <Input inputMode="decimal" value={f.rate_pct || ""} onChange={set("rate_pct")} />
      </Field>
      <Field label="Original amount">
        <MoneyInput value={f.original_principal || ""} onChange={(v) => setF({ ...f, original_principal: v })} />
      </Field>
      <Field label="Approved amount (if released in stages)">
        <MoneyInput value={f.approved_amount || ""} onChange={(v) => setF({ ...f, approved_amount: v })} />
      </Field>
      <Field label="Months">
        <Input inputMode="numeric" value={f.tenure_months || ""} onChange={set("tenure_months")} />
      </Field>
      <Field label="First instalment date">
        <Input type="date" value={f.first_due_date || ""} onChange={set("first_due_date")} />
      </Field>
      <label className="col-span-2 flex items-center gap-2 text-sm">
        <input type="checkbox" checked={!!f.build} onChange={(e) => setF({ ...f, build: e.target.checked })} />
        Work out the repayment schedule from these terms (an estimate until you have the lender's own)
      </label>
    </div>
  );
}
