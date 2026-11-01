"use client";

import { useState } from "react";
import { Alert, Badge, Card, Money, PageHeader, Row, Select, Stat } from "@/components/ui";
import { useApi } from "@/lib/api";
import { shortDate } from "@/lib/format";

const TONE: Record<string, "brand" | "warn" | "danger" | "info" | "neutral"> = {
  confirmed: "brand",
  estimated: "info",
  minimum: "warn",
  optional: "neutral",
  overdue: "danger",
  paid: "brand",
};

export default function DebtCalendar() {
  const [days, setDays] = useState("60");
  const cal = useApi<any>(`/debt-calendar?days=${days}`);
  const c = cal.data;
  return (
    <>
      <PageHeader
        title="Debt calendar"
        subtitle="Every loan, card, instalment and BNPL payment in one place. Each obligation appears once."
        action={
          <Select aria-label="Show next" value={days} onChange={(e) => setDays(e.target.value)} className="w-40">
            <option value="30">Next 30 days</option>
            <option value="60">Next 60 days</option>
            <option value="90">Next 90 days</option>
            <option value="180">Next 6 months</option>
          </Select>
        }
      />
      {c && (
        <>
          <div className="mb-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="Overdue" value={c.overdue} tone={Number(c.overdue) > 0 ? "warn" : undefined} />
            <Stat label="Required in this period" value={c.totals.required_in_period} />
            <Stat label="Spendable cash now" value={c.cash.spendable_now} />
            <Stat label="Cash left after payments" value={c.cash.after_payments} hint={`Up to ${shortDate(c.cash.through)}`} />
          </div>
          {Number(c.cash.shortfall) > 0 && (
            <div className="mb-4">
              <Alert tone="danger">
                Short by <Money value={c.cash.shortfall} /> before {shortDate(c.cash.through)}.{" "}
                {c.cash.shortfalls[0] && <>First shortfall at “{c.cash.shortfalls[0].label}” on {shortDate(c.cash.shortfalls[0].date)}.</>}
              </Alert>
            </div>
          )}
          <p className="mb-3 text-sm text-muted">
            Next salary: {c.next_salary.next_payday ? shortDate(c.next_salary.next_payday) : "not set"}
            {c.next_salary.expected_net ? <> · expected <Money value={c.next_salary.expected_net} /> net cash</> : null}
          </p>
          <Card title="Payments">
            {c.items.length === 0 && <p className="text-sm text-muted">Nothing due in this period.</p>}
            <ul className="divide-y divide-line">
              {c.items.map((i: any, n: number) => (
                <li key={n} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                  <span>
                    <span className="num text-muted">{shortDate(i.date)}</span> · {i.label} {i.sequence && <span className="text-muted">({i.sequence})</span>}
                    {i.memo && <span className="block text-xs text-muted">{i.memo}</span>}
                  </span>
                  <span className="flex items-center gap-2">
                    <Badge tone={TONE[i.status] ?? "neutral"}>{i.status}</Badge>
                    <Money value={i.amount} />
                  </span>
                </li>
              ))}
            </ul>
          </Card>
          {c.inside_card_payable.length > 0 && (
            <Card title="Instalments already inside your card payments" className="mt-4">
              {c.inside_card_payable.map((i: any, n: number) => (
                <Row key={n} label={`${i.card}: ${i.label}${i.of ? ` (${i.instalment_no}/${i.of})` : ""}`} value={<Money value={i.amount} />} />
              ))}
              <p className="mt-2 text-xs text-muted">Shown for information. They are part of the card amounts above, never added again.</p>
            </Card>
          )}
          <div className="mt-4 grid gap-4 lg:grid-cols-3">
            <Totals title="By day" data={c.totals.daily} />
            <Totals title="By week (starting Monday)" data={c.totals.weekly} />
            <Totals title="By month" data={c.totals.monthly} />
          </div>
          {c.monthly_commitments.annual_as_monthly.length > 0 && (
            <Card title="Yearly bills" className="mt-4">
              {c.monthly_commitments.annual_as_monthly.map((a: any, n: number) => (
                <Row key={n} label={`${a.label} — leaves your account on ${shortDate(a.actual_cash_date)}`} value={<><Money value={a.actual_amount} /> (<Money value={a.monthly_equivalent} /> a month)</>} />
              ))}
              <p className="mt-2 text-xs text-muted">{c.monthly_commitments.note}</p>
            </Card>
          )}
        </>
      )}
    </>
  );
}

function Totals({ title, data }: { title: string; data: Record<string, string> }) {
  const keys = Object.keys(data).sort();
  return (
    <Card title={title}>
      {keys.length === 0 && <p className="text-sm text-muted">—</p>}
      {keys.slice(0, 12).map((k) => (
        <Row key={k} label={k} value={<Money value={data[k]} />} />
      ))}
    </Card>
  );
}
