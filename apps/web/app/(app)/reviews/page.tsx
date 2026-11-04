"use client";

import { useState } from "react";
import { Alert, Badge, Card, Field, Input, Money, PageHeader, Row, Select } from "@/components/ui";
import { useApi } from "@/lib/api";
import { rm, shortDate } from "@/lib/format";

export default function ReviewsPage() {
  const [kind, setKind] = useState("month");
  const [ref, setRef] = useState("");
  const r = useApi<any>(`/reviews?kind=${kind}${ref ? `&ref=${ref}` : ""}`);
  const d = r.data;
  return (
    <>
      <PageHeader title="Reviews" subtitle="What actually happened — from your records. Incomplete records are said so." />
      <div className="mb-4 flex flex-wrap gap-3">
        <Field label="Review">
          <Select aria-label="Review kind" value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="month">Month</option>
            <option value="quarter">Quarter</option>
            <option value="year">Year</option>
          </Select>
        </Field>
        <Field label="Any date in the period">
          <Input aria-label="Review date" type="date" value={ref} onChange={(e) => setRef(e.target.value)} />
        </Field>
      </div>
      {r.error && <Alert tone="danger">{r.error.problem.detail}</Alert>}
      {d && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title={`${shortDate(d.period.start)} – ${shortDate(d.period.end)}`} action={<Badge tone={d.status === "complete" ? "brand" : "warn"}>{d.status === "complete" ? "Complete records" : "Incomplete records"}</Badge>}>
            {d.completeness_note && <div className="mb-2"><Alert tone="warn">{d.completeness_note}</Alert></div>}
            <p className="mb-1 text-xs text-muted">{d.actual.label}</p>
            <Row label="Take-home pay" value={<Money value={d.actual.take_home_pay} />} />
            <Row label="Other income" value={<Money value={d.actual.other_income} />} />
            <Row label="Your spending" value={<Money value={d.actual.personal_spending} />} />
            <Row label="Interest, profit & fees" value={<Money value={d.actual.financing_costs} />} />
            <Row label="Saved (income − spending − costs)" value={<>{rm(d.actual.saved)}{d.actual.saving_rate_pct ? ` (${d.actual.saving_rate_pct}%)` : ""}</>} strong />
            <Row label="Debt payments" value={<Money value={d.actual.debt_payments} />} />
            <p className="mt-2 text-xs font-medium">Top categories</p>
            {d.actual.top_categories.map((c: any) => <Row key={c.code} label={c.name} value={<Money value={c.amount} />} />)}
          </Card>
          <div className="space-y-4">
            <Card title="Compared with the previous period">
              {d.comparison ? (
                <>
                  <Row label="Spending change" value={<Money value={d.comparison.personal_spending_change} sign />} strong />
                  {d.comparison.by_category_change.map((c: any) => <Row key={c.code} label={c.name} value={<Money value={c.change} sign />} />)}
                </>
              ) : (
                <p className="text-sm text-muted">{d.comparison_note}</p>
              )}
            </Card>
            <Card title="Worth a look">
              {d.suggestions.length ? <ul className="list-disc space-y-1 pl-5 text-sm">{d.suggestions.map((s: string) => <li key={s}>{s}</li>)}</ul> : <p className="text-sm text-muted">Nothing stands out.</p>}
            </Card>
            {d.budgets.length > 0 && (
              <Card title="Budgets">
                {d.budgets.map((b: any) => <Row key={b.id} label={b.category} value={<>{rm(b.spent)} / {rm(b.budget)} {b.overspent ? <Badge tone="danger">over</Badge> : null}</>} />)}
              </Card>
            )}
            {d.goals.length > 0 && (
              <Card title="Goals">
                {d.goals.map((g: any) => <Row key={g.id} label={g.name} value={`${rm(g.current)} of ${rm(g.target)} (${g.pct}%)`} />)}
              </Card>
            )}
          </div>
        </div>
      )}
    </>
  );
}
