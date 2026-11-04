"use client";

import { useState } from "react";
import { AccountSelect, useAccounts } from "@/components/pickers";
import { Alert, Badge, Button, Card, Empty, Field, Input, Modal, Money, MoneyInput, PageHeader, Row, Select } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";
import { isZero, monthISO, rm, shortDate, todayISO } from "@/lib/format";

const EARN = [
  ["basic", "Basic salary"],
  ["fixed_allowance", "Fixed allowance"],
  ["variable_allowance", "Variable allowance"],
  ["overtime", "Overtime"],
  ["bonus", "Bonus"],
  ["commission", "Commission"],
  ["arrears", "Arrears"],
  ["other_earning", "Other earning"],
];
const DED = [
  ["employee_epf", "EPF (you)"],
  ["socso", "SOCSO"],
  ["skbbk", "Lindung 24 Jam (SKBBK)"],
  ["eis", "EIS"],
  ["pcb", "PCB / MTD (tax)"],
  ["zakat", "Zakat"],
  ["advance_recovery", "Salary advance recovery"],
  ["other_deduction", "Other deduction"],
];

export default function Income() {
  const sources = useApi<any[]>("/income-sources");
  const records = useApi<any[]>("/income-records");
  const epf = useApi<any>("/retirement/epf");
  const accounts = useAccounts();
  const [modal, setModal] = useState<{ type: "source" | "record" | "breakdown" | "epf"; rec?: any } | null>(null);
  const name = (id: string) => sources.data?.find((s) => s.id === id)?.name ?? "";
  const reload = () => {
    sources.reload();
    records.reload();
    epf.reload();
  };
  return (
    <>
      <PageHeader
        title="Income"
        subtitle="Salary, deductions and take-home pay. Salary is counted once even when you add the payslip later."
        action={
          <div className="flex gap-2">
            <Button variant="secondary" onClick={() => setModal({ type: "source" })}>
              Add income source
            </Button>
            <Button onClick={() => setModal({ type: "record" })} disabled={!sources.data?.length}>
              Record salary
            </Button>
          </div>
        }
      />
      <SalaryDashboard />
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Income sources">
          {sources.data?.length === 0 && <p className="text-sm text-muted">Add your employer to start.</p>}
          {(sources.data ?? []).map((s) => (
            <div key={s.id} className="border-b border-line py-2 text-sm last:border-0">
              <p className="font-medium">{s.name}</p>
              <p className="text-xs text-muted">
                {s.payday_day ? `Payday: ${s.payday_day}th` : "Payday not set — set it to use the salary-cycle view"} · {s.worker_status === "foreign" ? "foreign worker" : s.worker_status === "local" ? "local worker" : "worker status not set"}
              </p>
            </div>
          ))}
        </Card>
        <Card title="EPF" action={epf.data?.verified ? <Badge tone="brand">verified {shortDate(epf.data.verified_as_of)}</Badge> : <Badge>unverified</Badge>}>
          <Row label="Recorded in Finsight" value={<Money value={epf.data?.ledger_balance} />} />
          {epf.data?.last_official && <Row label={`Official (${shortDate(epf.data.last_official.as_of)})`} value={<Money value={epf.data.last_official.amount} />} />}
          {epf.data?.unreconciled_difference && !isZero(epf.data.unreconciled_difference) && (
            <Row label="Not yet explained" value={<Money value={epf.data.unreconciled_difference} />} />
          )}
          <Button size="sm" variant="secondary" className="mt-2" onClick={() => setModal({ type: "epf" })}>
            Enter official EPF balance
          </Button>
          <p className="mt-2 text-xs text-muted">Retirement savings — never counted as spendable cash.</p>
        </Card>
        <Card title="How salary is treated">
          <ul className="list-disc space-y-1 pl-4 text-xs text-muted">
            <li>Your EPF contribution goes to your retirement savings, not spending.</li>
            <li>PCB is tax withheld — not a refund you're owed, and not your final tax: that is set by your annual assessment.</li>
            <li>Employer contributions never count as take-home pay.</li>
            <li>Adding a payslip later never changes the bank deposit.</li>
          </ul>
        </Card>
      </div>

      <h2 className="mb-3 mt-6 text-sm font-semibold text-muted">Pay periods</h2>
      {records.data?.length === 0 && <Empty title="No salary recorded yet">Record the amount you received — you can add the payslip breakdown anytime.</Empty>}
      <div className="grid gap-3 md:grid-cols-2">
        {(records.data ?? []).map((r) => {
          const earnings = r.lines.filter((l: any) => l.side === "earning");
          const deductions = r.lines.filter((l: any) => l.side === "employee_deduction");
          const employer = r.lines.filter((l: any) => l.side === "employer_contribution");
          return (
            <Card key={r.id} title={`${name(r.income_source_id)} · ${shortDate(r.pay_period_start)} – ${shortDate(r.pay_period_end)}`} action={<Badge tone={r.status === "net_only" ? "neutral" : "brand"}>{r.status === "net_only" ? "Net only" : "Breakdown"}</Badge>}>
              <Row label="Take-home (received)" value={<Money value={r.deposit_amount ?? r.net_amount} className="font-semibold" />} />
              {r.gross_amount && <Row label="Gross" value={<Money value={r.gross_amount} />} />}
              {deductions.map((d: any) => (
                <div key={d.type}>
                  <Row label={DED.find((x) => x[0] === d.type)?.[1] ?? d.type} value={<Money value={`-${d.amount}`} />} />
                  {d.type === "zakat" && (
                    <label className="flex items-center gap-2 pb-1 text-xs text-muted">
                      <input
                        type="checkbox"
                        checked={d.rebate_eligible === true}
                        onChange={(e) =>
                          api(`/income-records/${r.id}/zakat`, { method: "POST", body: { rebate_eligible: e.target.checked } }).then(() => records.reload())
                        }
                      />
                      {d.rebate_eligible === null || d.rebate_eligible === undefined
                        ? "Counts for the zakat tax rebate? (not confirmed yet)"
                        : "Counts for the zakat tax rebate (confirmed by you)"}
                    </label>
                  )}
                </div>
              ))}
              {earnings.length > 1 && (
                <details className="text-xs text-muted">
                  <summary className="cursor-pointer">Earnings</summary>
                  {earnings.map((e: any) => (
                    <Row key={e.type} label={EARN.find((x) => x[0] === e.type)?.[1] ?? e.type} value={<Money value={e.amount} />} />
                  ))}
                </details>
              )}
              {employer.map((e: any) => (
                <Row key={e.type} label="Employer EPF (not take-home)" value={<Money value={e.amount} />} />
              ))}
              {r.unexplained_difference && !isZero(r.unexplained_difference) && (
                <Alert tone="warn">Deposit differs from payslip net by {rm(r.unexplained_difference)}. Check for adjustments or a split deposit.</Alert>
              )}
              <Button size="sm" variant="secondary" className="mt-2" onClick={() => setModal({ type: "breakdown", rec: r })}>
                {r.status === "net_only" ? "Add payslip breakdown" : "Revise payslip"}
              </Button>
            </Card>
          );
        })}
      </div>

      <Modal open={!!modal} onClose={() => setModal(null)} title={{ source: "Add income source", record: "Record salary", breakdown: "Payslip breakdown", epf: "Official EPF balance" }[modal?.type ?? "source"]} wide={modal?.type === "breakdown" || modal?.type === "record"}>
        {modal?.type === "source" && <SourceForm accounts={accounts.data} onDone={() => { setModal(null); reload(); }} />}
        {modal?.type === "record" && <RecordForm sources={sources.data ?? []} accounts={accounts.data} onDone={() => { setModal(null); reload(); }} />}
        {modal?.type === "breakdown" && <BreakdownForm rec={modal.rec} onDone={() => { setModal(null); reload(); }} />}
        {modal?.type === "epf" && <EpfForm onDone={() => { setModal(null); reload(); }} />}
      </Modal>
    </>
  );
}

function useErr() {
  const [err, setErr] = useState<string | null>(null);
  const wrap = (fn: () => Promise<void>) => async () => {
    try {
      setErr(null);
      await fn();
    } catch (e) {
      const p = (e as ApiError).problem;
      setErr(p.errors?.length ? p.errors.map((x) => `${x.field} ${x.message}`).join(" · ") : p.detail);
    }
  };
  return { err, wrap };
}

function SourceForm({ accounts, onDone }: { accounts: any; onDone: (s: any) => void }) {
  const [f, setF] = useState<any>({ name: "", employer: "", worker_status: "local" });
  const { err, wrap } = useErr();
  return (
    <div className="space-y-3">
      <Field label="Name">
        <Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="e.g. Acme salary" />
      </Field>
      <Field label="Employer">
        <Input value={f.employer} onChange={(e) => setF({ ...f, employer: e.target.value })} />
      </Field>
      <Field label="Paid into">
        <AccountSelect accounts={accounts} kinds={["bank", "ewallet", "cash"]} value={f.deposit_account_id || ""} onChange={(v) => setF({ ...f, deposit_account_id: v })} />
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Payday (day of month)" hint="Optional — never guessed">
          <Input inputMode="numeric" value={f.payday_day || ""} onChange={(e) => setF({ ...f, payday_day: e.target.value.replace(/\D/g, "") })} />
        </Field>
        <Field label="Worker status" hint="Affects Lindung 24 Jam (voluntary for locals)">
          <Select value={f.worker_status} onChange={(e) => setF({ ...f, worker_status: e.target.value })}>
            <option value="local">Malaysian / local</option>
            <option value="foreign">Foreign worker</option>
            <option value="unknown">Not sure</option>
          </Select>
        </Field>
      </div>
      {err && <Alert tone="danger">{err}</Alert>}
      <Button
        className="w-full"
        onClick={wrap(async () => {
          const s = await api("/income-sources", { method: "POST", body: { ...f, payday_day: f.payday_day ? Number(f.payday_day) : undefined, deposit_account_id: f.deposit_account_id || undefined, employer: f.employer || undefined } });
          onDone(s);
        })}
      >
        Save
      </Button>
    </div>
  );
}

function periodOf(month: string) {
  const [y, m] = month.split("-").map(Number);
  const last = new Date(y, m, 0).getDate();
  return { start: `${month}-01`, end: `${month}-${String(last).padStart(2, "0")}` };
}

function RecordForm({ sources, accounts, onDone }: { sources: any[]; accounts: any; onDone: () => void }) {
  const [f, setF] = useState<any>({ source: sources[0]?.id || "", month: monthISO(), amount: "", date: todayISO(), account: sources[0]?.deposit_account_id || "" });
  const [withBd, setWithBd] = useState(false);
  const [bd, setBd] = useState<Record<string, string>>({});
  const { err, wrap } = useErr();
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Income source">
          <Select value={f.source} onChange={(e) => setF({ ...f, source: e.target.value })}>
            {sources.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Pay month">
          <Input type="month" value={f.month} onChange={(e) => setF({ ...f, month: e.target.value })} />
        </Field>
        <Field label="Amount received in bank">
          <MoneyInput value={f.amount} onChange={(v) => setF({ ...f, amount: v })} />
        </Field>
        <Field label="Received on">
          <Input type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} />
        </Field>
        <Field label="Into">
          <AccountSelect accounts={accounts} kinds={["bank", "ewallet", "cash"]} value={f.account} onChange={(v) => setF({ ...f, account: v })} />
        </Field>
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={withBd} onChange={(e) => setWithBd(e.target.checked)} /> I have the payslip — add the breakdown now
      </label>
      {withBd && <BreakdownFields bd={bd} setBd={setBd} />}
      {err && <Alert tone="danger">{err}</Alert>}
      <Button
        className="w-full"
        onClick={wrap(async () => {
          const p = periodOf(f.month);
          await api("/income-records", {
            method: "POST",
            body: { income_source_id: f.source, pay_period_start: p.start, pay_period_end: p.end, deposit: { account_id: f.account, date: f.date, amount: f.amount }, breakdown: withBd ? toBreakdown(bd) : undefined },
          });
          onDone();
        })}
      >
        Save
      </Button>
    </div>
  );
}

function toBreakdown(bd: Record<string, string>) {
  const pick = (list: string[][]) => list.filter(([k]) => bd[k]).map(([k]) => ({ type: k, amount: bd[k] }));
  return {
    earnings: pick(EARN),
    employee_deductions: pick(DED),
    employer_contributions: bd.employer_epf ? [{ type: "employer_epf", amount: bd.employer_epf }] : [],
    stated_net: bd.stated_net || undefined,
  };
}

function BreakdownFields({ bd, setBd }: { bd: Record<string, string>; setBd: (x: Record<string, string>) => void }) {
  const f = (k: string, label: string) => (
    <Field key={k} label={label}>
      <MoneyInput value={bd[k] || ""} onChange={(v) => setBd({ ...bd, [k]: v })} />
    </Field>
  );
  return (
    <div className="space-y-4 rounded-xl border border-line p-4">
      <p className="text-xs font-semibold uppercase text-muted">Earnings</p>
      <div className="grid gap-3 sm:grid-cols-3">{EARN.map(([k, l]) => f(k, l))}</div>
      <p className="text-xs font-semibold uppercase text-muted">Your deductions</p>
      <div className="grid gap-3 sm:grid-cols-3">{DED.map(([k, l]) => f(k, l))}</div>
      <p className="text-xs font-semibold uppercase text-muted">Employer & check</p>
      <div className="grid gap-3 sm:grid-cols-3">
        {f("employer_epf", "Employer EPF (not take-home)")}
        {f("stated_net", "Net pay printed on payslip")}
      </div>
      <p className="text-xs text-muted">Leave blank what isn't on your payslip. Finsight checks that earnings minus deductions equals the net pay.</p>
    </div>
  );
}

function BreakdownForm({ rec, onDone }: { rec: any; onDone: () => void }) {
  const init: Record<string, string> = {};
  for (const l of rec.lines) init[l.type] = l.amount;
  const [bd, setBd] = useState<Record<string, string>>(init);
  const { err, wrap } = useErr();
  return (
    <div className="space-y-3">
      <Alert tone="info">Your bank deposit ({rm(rec.deposit_amount)}) stays exactly as recorded. This only adds the detail.</Alert>
      <BreakdownFields bd={bd} setBd={setBd} />
      {err && <Alert tone="danger">{err}</Alert>}
      <Button
        className="w-full"
        onClick={wrap(async () => {
          await api(`/income-records/${rec.id}/breakdown`, { method: "PATCH", body: toBreakdown(bd) });
          onDone();
        })}
      >
        Save breakdown
      </Button>
    </div>
  );
}

function EpfForm({ onDone }: { onDone: () => void }) {
  const [f, setF] = useState<any>({ official_balance: "", as_of: todayISO() });
  const [items, setItems] = useState<any[]>([]);
  const { err, wrap } = useErr();
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3">
        <Field label="Balance on your EPF statement">
          <MoneyInput value={f.official_balance} onChange={(v) => setF({ ...f, official_balance: v })} />
        </Field>
        <Field label="As of">
          <Input type="date" value={f.as_of} onChange={(e) => setF({ ...f, as_of: e.target.value })} />
        </Field>
      </div>
      <p className="text-sm text-muted">Finsight compares this with what it has recorded. Only add explanations you can see on your statement — nothing is guessed.</p>
      {items.map((it, i) => (
        <div key={i} className="grid gap-2 rounded-lg border border-line p-3 sm:grid-cols-3">
          <Select value={it.kind} onChange={(e) => setItems(items.map((x, j) => (j === i ? { ...x, kind: e.target.value } : x)))}>
            <option value="employer_contributions">Employer contributions</option>
            <option value="dividend">Dividend</option>
            <option value="pre_finsight_opening">Balance before I started Finsight</option>
            <option value="transfer_in">Transfer in</option>
            <option value="other_adjustment">Other adjustment</option>
          </Select>
          <MoneyInput value={it.amount} onChange={(v) => setItems(items.map((x, j) => (j === i ? { ...x, amount: v } : x)))} />
          <label className="flex items-center gap-2 text-xs">
            <input type="checkbox" checked={!!it.confirmed} onChange={(e) => setItems(items.map((x, j) => (j === i ? { ...x, confirmed: e.target.checked } : x)))} /> It's on my statement
          </label>
        </div>
      ))}
      <Button size="sm" variant="secondary" onClick={() => setItems([...items, { kind: "employer_contributions", amount: "" }])}>
        Add explanation
      </Button>
      {err && <Alert tone="danger">{err}</Alert>}
      <Button
        className="w-full"
        onClick={wrap(async () => {
          await api("/retirement/epf/reconcile", {
            method: "POST",
            body: { ...f, explained: items.filter((x) => x.amount).map((x) => ({ kind: x.kind, amount: x.amount, evidence: x.confirmed ? { user_confirmed: true } : undefined })) },
          });
          onDone();
        })}
      >
        Compare
      </Button>
    </div>
  );
}

function SalaryDashboard() {
  const sd = useApi<any[]>("/income/salary-dashboard");
  if (!sd.data?.length) return null;
  return (
    <Card className="mb-4" title="Salary dashboard">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-muted">
            <tr>
              <th className="py-1">Month</th>
              <th>Source</th>
              <th className="text-right">Gross</th>
              <th className="text-right">Your deductions</th>
              <th className="text-right">Take-home</th>
              <th className="text-right">Employer adds (not cash)</th>
              <th className="text-right">Deduction %</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {sd.data.map((r: any) => (
              <tr key={r.source + r.period}>
                <td className="py-1">{r.period}</td>
                <td>{r.source}</td>
                <td className="text-right">{r.gross ? <Money value={r.gross} /> : "—"}</td>
                <td className="text-right">{r.employee_deductions ? <Money value={r.employee_deductions} /> : "—"}</td>
                <td className="text-right">
                  <Money value={r.net} /> {r.deposit_received ? "" : <Badge tone="warn">not received</Badge>}
                </td>
                <td className="text-right">{r.employer_contributions ? <Money value={r.employer_contributions} /> : "—"}</td>
                <td className="text-right">{r.effective_deduction_pct ? `${r.effective_deduction_pct}%` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-muted">Employer EPF / SOCSO / EIS are shown for information — they are never part of your take-home cash. “—” means only the net pay was entered (add the payslip for the breakdown).</p>
    </Card>
  );
}

