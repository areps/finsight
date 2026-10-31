"use client";

import Link from "next/link";
import { Card, Empty, Money, PageHeader, Row } from "@/components/ui";
import { useApi } from "@/lib/api";
import { isZero, shortDate } from "@/lib/format";

export default function Reimbursements() {
  const r = useApi<any>("/reimbursements");
  const people = (r.data?.people ?? []).filter((p: any) => !isZero(p.outstanding) || p.items.length);
  return (
    <>
      <PageHeader
        title="Someone still owes me"
        subtitle="Shares of purchases you paid for others."
        action={
          <Link href="/transactions/new" className="text-sm font-semibold text-brand">
            Record a payback →
          </Link>
        }
      />
      {r.data && (
        <div className="mb-4 grid grid-cols-3 gap-3">
          <Card>
            <Row label="Their shares" value={<Money value={r.data.totals.reimbursable} />} />
          </Card>
          <Card>
            <Row label="Paid back" value={<Money value={r.data.totals.reimbursed} />} />
          </Card>
          <Card>
            <Row label="Still owed" value={<Money value={r.data.totals.outstanding} className="font-semibold" />} />
          </Card>
        </div>
      )}
      {r.data && people.length === 0 && <Empty title="Nobody owes you">Use "I paid for others (split)" when you pay for a group.</Empty>}
      <div className="grid gap-4 md:grid-cols-2">
        {people.map((p: any) => (
          <Card key={p.counterparty_id} title={p.name} action={<Money value={p.outstanding} className="font-semibold" />}>
            <ul className="divide-y divide-line text-sm">
              {p.items.map((i: any) => (
                <li key={i.portion_id} className="py-2">
                  <div className="flex justify-between">
                    <span className="font-medium">{i.merchant}</span>
                    <span className="text-xs text-muted">{shortDate(i.date)}</span>
                  </div>
                  <div className="mt-1 grid grid-cols-3 text-xs text-muted">
                    <span>
                      Paid total <Money value={i.total_paid} />
                    </span>
                    <span>
                      Their share <Money value={i.share} />
                    </span>
                    <span className="text-right">
                      Still owed <Money value={i.still_owed} className="font-semibold text-ink" />
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          </Card>
        ))}
      </div>
    </>
  );
}
