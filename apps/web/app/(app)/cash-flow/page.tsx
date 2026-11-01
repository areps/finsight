"use client";

import { useState } from "react";
import { Alert, Badge, Card, Field, Input, Money, PageHeader, Row, Select } from "@/components/ui";
import { useApi } from "@/lib/api";
import { monthISO } from "@/lib/format";

export default function CashFlow() {
  const [anchor, setAnchor] = useState(monthISO());
  const [period, setPeriod] = useState("calendar");
  const r = useApi<any>(`/cash-flow?period=${period}&anchor=${anchor}`);
  const c = r.data?.cash;
  const p = r.data?.personal;
  return (
    <>
      <PageHeader title="Cash flow" subtitle="Money that actually moved in your bank, cash and eWallet accounts. Moves between your own accounts cancel out." />
      <div className="mb-4 grid max-w-md grid-cols-2 gap-3">
        <Field label="Month">
          <Input type="month" aria-label="Month" value={anchor} onChange={(e) => e.target.value && setAnchor(e.target.value)} />
        </Field>
        <Field label="Period">
          <Select aria-label="Period" value={period} onChange={(e) => setPeriod(e.target.value)}>
            <option value="calendar">Calendar month</option>
            <option value="salary_cycle">Salary to salary</option>
          </Select>
        </Field>
      </div>
      {r.error && <Alert tone="danger">{r.error.problem.detail}</Alert>}
      {c && (
        <div className="grid gap-4 md:grid-cols-2">
          <Card title={`${r.data.period.start} to ${r.data.period.end}`}>
            <Row label="Opening balance" value={<Money value={c.opening_balance} />} />
            {c.inflows.map((x: any) => (
              <Row key={x.key} label={`+ ${x.label}`} value={<Money value={x.amount} />} />
            ))}
            {c.outflows.map((x: any) => (
              <Row key={x.key} label={x.label} value={<Money value={x.amount} />} />
            ))}
            {c.other.map((x: any) => (
              <Row key={x.key} label={x.label} value={<Money value={x.amount} />} />
            ))}
            <Row label="Closing balance" value={<Money value={c.closing_balance} className="font-semibold" />} strong />
            <p className="mt-2 text-xs text-muted">
              {c.reconciles ? <Badge tone="brand">Reconciles</Badge> : <Badge tone="warn">Does not reconcile</Badge>} {c.internal_transfers_cancelled} move(s) between your own accounts cancelled out.
            </p>
            <p className="mt-1 text-xs text-muted">{c.note}</p>
          </Card>
          <div className="space-y-4">
            <Card title="Against your statements">
              {c.statement_checks.length === 0 && <p className="text-sm text-muted">No posted statement ends in this period.</p>}
              {c.statement_checks.map((s: any, i: number) => (
                <div key={i} className="mb-1 text-sm">
                  <Row label={`${s.account} on ${s.period_end}`} value={<Badge tone={s.status === "agrees" ? "brand" : "warn"}>{s.status === "agrees" ? "agrees" : `differs by RM${s.difference}`}</Badge>} />
                </div>
              ))}
            </Card>
            <Card title="Paybacks and pass-through (kept separate)">
              <Row label="Paybacks received" value={<Money value={c.separate.reimbursements_received} />} />
              <Row label="Pass-through money in" value={<Money value={c.separate.pass_through_in} />} />
              <Row label="Pass-through money out" value={<Money value={c.separate.pass_through_out} />} />
              <p className="mt-2 text-xs text-muted">{c.separate.note}</p>
            </Card>
            <Card title="Your economic view (not bank cash flow)">
              <Row label="Earned income" value={<Money value={p.earned_income} />} />
              <Row label="Statutory deductions" value={<Money value={p.statutory_deductions} />} />
              <Row label="Your spending" value={<Money value={p.personally_funded_spending} />} />
              <Row label="Financing costs" value={<Money value={p.financing_costs} />} />
              <Row label="Net generated" value={<Money value={p.net_generation} className="font-semibold" />} strong />
              <Row label="Still owed to you" value={<Money value={p.unreimbursed_advances} />} />
              <Row label="Change in card spending not yet paid" value={<Money value={p.change_in_unfunded_card_spending} />} />
              <p className="mt-2 text-xs text-muted">{p.note}</p>
            </Card>
          </div>
        </div>
      )}
    </>
  );
}
