"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { Alert, Badge, Button, Card, Field, Input, Money, PageHeader, Row, Select } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";
import { shortDate } from "@/lib/format";

const SIDE: Record<string, string> = {
  earning: "Earnings",
  employee_deduction: "Your deductions",
  employer_contribution: "Employer contributions (not your cash)",
};
const TYPES: Record<string, [string, string][]> = {
  earning: [
    ["basic", "Basic salary"],
    ["fixed_allowance", "Fixed allowance"],
    ["variable_allowance", "Variable allowance"],
    ["overtime", "Overtime"],
    ["bonus", "Bonus"],
    ["commission", "Commission"],
    ["arrears", "Arrears"],
    ["other_earning", "Other earning"],
  ],
  employee_deduction: [
    ["employee_epf", "EPF (to your retirement savings)"],
    ["socso", "SOCSO"],
    ["skbbk", "Lindung 24 Jam (SKBBK)"],
    ["eis", "EIS"],
    ["pcb", "PCB / income tax withheld (not final tax)"],
    ["zakat", "Zakat"],
    ["advance_recovery", "Salary advance recovery"],
    ["other_deduction", "Other deduction"],
  ],
  employer_contribution: [
    ["employer_epf", "Employer EPF"],
    ["employer_socso", "Employer SOCSO"],
    ["employer_eis", "Employer EIS"],
    ["other_employer", "Other employer contribution"],
  ],
};
const TONE: Record<string, "brand" | "danger" | "warn" | "neutral"> = { pass: "brand", fail: "danger", warn: "warn", "n/a": "neutral" };

export default function PayslipReview() {
  const { id } = useParams<{ id: string }>();
  const ps = useApi<any>(`/payslips/${id}`);
  const sources = useApi<any[]>("/income-sources");
  const [err, setErr] = useState<string | null>(null);
  if (ps.error) return <Alert tone="danger">{ps.error.problem.detail}</Alert>;
  if (!ps.data) return <p className="text-sm text-muted">Loading…</p>;
  const p = ps.data;
  const staged = p.status === "staged";
  const run = async (fn: () => Promise<any>) => {
    setErr(null);
    try {
      ps.setData(await fn());
    } catch (x) {
      setErr((x as ApiError).problem.detail);
    }
  };
  return (
    <>
      <PageHeader
        title="Review payslip"
        subtitle={`${p.employer ?? "Employer not read"} · ${p.period_start ? `${shortDate(p.period_start)} – ${shortDate(p.period_end)}` : "pay period not read"}`}
        action={
          <Link href="/imports" className="text-sm font-semibold text-brand">
            ← All documents
          </Link>
        }
      />
      <div className="mb-4 flex flex-wrap gap-2">
        <Badge tone={p.readiness === "ready" ? "brand" : "danger"}>{p.readiness === "ready" ? "Adds up" : "Doesn't add up yet"}</Badge>
        <Badge tone={p.status === "posted" ? "neutral" : "info"}>{p.status === "posted" ? "Posted" : p.status === "rejected" ? "Rejected" : "Not posted yet"}</Badge>
      </div>
      {err && (
        <div className="mb-4">
          <Alert tone="danger">{err}</Alert>
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-4">
          <Card title="Payslip">
            {staged ? (
              <Field label="Income source">
                <Select value={p.income_source_id ?? ""} onChange={(e) => run(() => api(`/payslips/${p.id}`, { method: "PATCH", body: { income_source_id: e.target.value || null } }))}>
                  <option value="">Choose…</option>
                  {(sources.data ?? []).map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.name}
                    </option>
                  ))}
                </Select>
              </Field>
            ) : (
              <Row label="Income source" value={(sources.data ?? []).find((x) => x.id === p.income_source_id)?.name ?? "—"} />
            )}
            <Row label="Pay date" value={shortDate(p.pay_date)} />
            <Row label="Gross pay (printed)" value={<Money value={p.stated_gross} />} />
            <Row label="Total deductions (printed)" value={<Money value={p.stated_total_deductions} />} />
            <Row label="Net pay (printed)" value={<Money value={p.stated_net} />} strong />
            <p className="mt-2 text-xs text-muted">
              The payslip is evidence of what you earned and what was deducted; your bank deposit is evidence of the cash. Finsight links them so salary is counted once.
              Statutory rates are not checked yet — the payslip&apos;s own figures are used.
            </p>
          </Card>
          <Card title="Checks">
            <ul className="space-y-1.5 text-sm">
              {p.validation.map((c: any) => (
                <li key={c.check} className="flex items-start gap-2">
                  <Badge tone={TONE[c.status]}>{c.status}</Badge>
                  <span>{c.detail}</span>
                </li>
              ))}
            </ul>
          </Card>
        </div>
        <div className="space-y-4">
          {Object.keys(SIDE).map((side) => (
            <Card key={side} title={SIDE[side]}>
              {p.items
                .filter((i: any) => i.side === side)
                .map((i: any) => (
                  <ItemRow key={i.id} i={i} staged={staged} run={run} />
                ))}
            </Card>
          ))}
          {staged && (
            <Card title="Post to your ledger">
              <div className="flex flex-wrap gap-2">
                <Button disabled={p.readiness !== "ready"} onClick={() => run(() => api(`/payslips/${p.id}/post`, { method: "POST", body: {}, idempotent: true }))}>
                  Post payslip
                </Button>
                <Button
                  variant="ghost"
                  onClick={() => {
                    const r = prompt("Why reject this payslip?");
                    if (r) run(() => api(`/payslips/${p.id}/reject`, { method: "POST", body: { reason: r } }));
                  }}
                >
                  Reject
                </Button>
              </div>
            </Card>
          )}
        </div>
      </div>
    </>
  );
}

function ItemRow({ i, staged, run }: { i: any; staged: boolean; run: (fn: () => Promise<any>) => void }) {
  const [amount, setAmount] = useState(i.amount);
  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-line py-2 last:border-0">
      <div className="min-w-0 flex-1">
        <p className="text-sm">{i.label}</p>
        {!i.type && <Badge tone="warn">Choose what this is</Badge>}
        {i.edited && <Badge tone="info">Edited</Badge>}
      </div>
      {staged ? (
        <>
          <Select className="w-56" aria-label={`Type of ${i.label}`} value={i.type ?? ""} onChange={(e) => run(() => api(`/payslip-items/${i.id}`, { method: "PATCH", body: { type: e.target.value } }))}>
            <option value="">Choose…</option>
            {TYPES[i.side].map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </Select>
          <Input
            className="w-28 text-right"
            aria-label={`Amount of ${i.label}`}
            inputMode="decimal"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            onBlur={() => amount !== i.amount && run(() => api(`/payslip-items/${i.id}`, { method: "PATCH", body: { amount } }))}
          />
        </>
      ) : (
        <Money value={i.amount} className="text-sm" />
      )}
    </div>
  );
}
