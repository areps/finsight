"use client";

import { useState } from "react";
import { Alert, Badge, Card, Empty, Field, Input, Money, PageHeader, Row } from "@/components/ui";
import { useApi } from "@/lib/api";
import { monthISO, shortDate } from "@/lib/format";

const NATURE: Record<string, string> = { essential: "Essential", discretionary: "Discretionary", exceptional: "Exceptional", unclassified: "Not yet categorised" };

export default function Spending() {
  const [month, setMonth] = useState(monthISO());
  const r = useApi<any>(`/spending/month?month=${month}`);
  const cur = r.data?.current;
  return (
    <>
      <PageHeader title="Spending" subtitle="What you spent this month, once. Card top-ups, transfers and card bill payments are not spending." />
      <div className="mb-4 max-w-xs">
        <Field label="Month">
          <Input type="month" aria-label="Month" value={month} onChange={(e) => e.target.value && setMonth(e.target.value)} />
        </Field>
      </div>
      {r.error && <Alert tone="danger">{r.error.problem.detail}</Alert>}
      {cur && (
        <>
          {r.data.like_for_like_note && <Alert tone="info">{r.data.like_for_like_note}</Alert>}
          <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Card>
              <Row label="Gross paid to merchants" value={<Money value={cur.gross.total} className="font-semibold" />} />
            </Card>
            <Card>
              <Row label="Your net spending" value={<Money value={cur.net_personal.total} className="font-semibold" />} />
            </Card>
            <Card>
              <Row label="Other people's share" value={<Money value={cur.bridge.less_other_peoples_share} />} />
            </Card>
            <Card>
              <Row label="Paid by card" value={cur.gross.card_funded_share_pct ? `${cur.gross.card_funded_share_pct}%` : "–"} />
            </Card>
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            <Card title="From gross to your spending">
              <Row label="Gross merchant spending" value={<Money value={cur.bridge.gross_merchant_spending} />} />
              <Row label="less other people's share" value={<Money value={cur.bridge.less_other_peoples_share} />} />
              <Row label="less paid on someone's behalf" value={<Money value={cur.bridge.less_paid_on_behalf} />} />
              <Row label="less refunds" value={<Money value={cur.bridge.less_refunds} />} />
              <Row label="Net personal spending" value={<Money value={cur.bridge.net_personal} className="font-semibold" />} strong />
            </Card>
            <Card title="Essential vs discretionary">
              {Object.entries(cur.net_personal.by_nature).map(([k, v]: any) => (
                <Row key={k} label={NATURE[k] ?? k} value={<Money value={v} />} />
              ))}
              <p className="mt-2 text-xs text-muted">{cur.net_personal.nature_note}</p>
            </Card>
            <Card title="By category (compared with last month)">
              {r.data.categories.length === 0 && <Empty title="No spending this month" />}
              <ul className="divide-y divide-line text-sm">
                {r.data.categories.map((c: any) => (
                  <li key={c.code} className="flex items-center justify-between py-2">
                    <span>{c.name}</span>
                    <span className="flex items-center gap-3">
                      <Money value={c.current} />
                      <span className="text-xs text-muted">
                        was <Money value={c.previous} />
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
              <p className="mt-2 text-xs text-muted">{r.data.interpretation_note}</p>
            </Card>
            <Card title="Top merchants">
              <ul className="divide-y divide-line text-sm">
                {cur.top_merchants.map((m: any) => (
                  <li key={m.name} className="flex items-center justify-between py-2">
                    <span>{m.name}</span>
                    <span className="text-right">
                      <Money value={m.gross} /> <span className="text-xs text-muted">yours <Money value={m.personal} /></span>
                    </span>
                  </li>
                ))}
              </ul>
            </Card>
            <Card title="Moved, not spent" className="md:col-span-2">
              <p className="mb-2 text-xs text-muted">{cur.moved_not_spent.note}</p>
              <Row label="Total moved between your accounts" value={<Money value={cur.moved_not_spent.total} />} />
              <ul className="mt-2 divide-y divide-line text-sm">
                {cur.moved_not_spent.items.map((i: any) => (
                  <li key={i.event_id} className="flex justify-between py-1.5">
                    <span>
                      {shortDate(i.date)} · {i.description} <Badge>{i.kind.replace("_", " ")}</Badge>
                    </span>
                    <Money value={i.amount} />
                  </li>
                ))}
              </ul>
            </Card>
          </div>
        </>
      )}
    </>
  );
}
