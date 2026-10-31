"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { Badge, Card, Money, PageHeader, Row } from "@/components/ui";
import { useApi } from "@/lib/api";
import { EVENT_LABEL, isZero, KIND_LABEL, shortDate } from "@/lib/format";

export default function AccountDetail() {
  const { id } = useParams<{ id: string }>();
  const acc = useApi<any>(`/accounts/${id}`);
  const ledger = useApi<any[]>(`/accounts/${id}/ledger`);
  const a = acc.data;
  if (!a) return <p className="text-sm text-muted">Loading…</p>;
  const owed = ["credit_card", "loan", "bnpl"].includes(a.kind);
  return (
    <>
      <PageHeader title={a.nickname} subtitle={`${KIND_LABEL[a.kind]}${a.masked_number ? ` ••${a.masked_number}` : ""}`} />
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title={owed ? "Owed" : "Balance"}>
          <p className="text-3xl font-bold num">
            <Money value={a.balance} />
          </p>
          {a.spendable_balance && !isZero(a.set_aside) && (
            <div className="mt-2">
              <Row label="Spendable" value={<Money value={a.spendable_balance} />} />
              <Row label={<Link href="/set-aside" className="hover:underline">Set aside</Link>} value={<Money value={a.set_aside} />} />
            </div>
          )}
          {a.kind === "loan" && a.loan && (
            <div className="mt-2">
              <Row label="Verified principal" value={<Money value={a.loan.verified_principal} />} />
              {!isZero(a.loan.awaiting_allocation) && <Row label="Payments waiting for split" value={<Money value={a.loan.awaiting_allocation} />} />}
              <Link href="/loans" className="text-sm text-brand">Loan details →</Link>
            </div>
          )}
          {a.kind === "credit_card" && <Link href="/cards" className="mt-2 block text-sm text-brand">Statements & due dates →</Link>}
        </Card>
        <Card title="History" className="lg:col-span-2 p-0 sm:p-0">
          <ul className="divide-y divide-line">
            {[...(ledger.data ?? [])].reverse().map((l, i) => (
              <li key={i} className="flex items-center justify-between gap-3 px-4 py-2.5 text-sm">
                <div>
                  <p className="font-medium">{l.memo || EVENT_LABEL[l.kind] || l.kind}</p>
                  <p className="text-xs text-muted">
                    {shortDate(l.date)} {l.set_aside && <Badge tone="warn">set aside</Badge>} {l.line_role === "fund_movement" && <Badge>label change</Badge>}
                  </p>
                </div>
                <div className="text-right">
                  <Money value={l.amount} sign />
                  <p className="text-xs text-muted">
                    <Money value={l.running_balance} />
                  </p>
                </div>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </>
  );
}
