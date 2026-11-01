"use client";

import Link from "next/link";
import { useState } from "react";
import { Alert, Badge, Button, Card, Empty, Money, PageHeader } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";
import { shortDate } from "@/lib/format";

const TYPE: Record<string, string> = {
  own_transfer: "Moved between your accounts",
  card_reload: "Card top-up of an eWallet",
  card_repayment: "Card bill payment",
  reimbursement: "Someone paid you back",
  refund: "Refund of a purchase",
  salary_deposit: "Salary deposit",
  pass_through: "Pass-through money",
};

export default function Unmatched() {
  const r = useApi<any>("/matching/unmatched");
  const [err, setErr] = useState<string | null>(null);
  async function act(id: string, what: "confirm" | "reject") {
    try {
      setErr(null);
      await api(`/matching/suggestions/${id}/${what}`, { method: "POST", body: {} });
      r.reload();
    } catch (e) {
      setErr((e as ApiError).problem.detail);
      r.reload();
    }
  }
  const d = r.data;
  return (
    <>
      <PageHeader title="Unmatched money review" subtitle="Money that isn't explained yet, and links Finsight thinks it found. Nothing changes until you confirm." />
      {err && <Alert tone="danger">{err}</Alert>}
      {d && (
        <div className="space-y-5">
          <section aria-label="Suggested links">
            <h2 className="mb-2 text-sm font-semibold text-muted">Suggested links ({d.suggestions.length})</h2>
            {d.suggestions.length === 0 && <Empty title="No suggestions">Equal amounts alone are never matched — there has to be other evidence.</Empty>}
            <div className="grid gap-3 md:grid-cols-2">
              {d.suggestions.map((g: any) => (
                <Card key={g.id} title={TYPE[g.type] ?? g.type} action={<Badge tone={g.confidence === "high" ? "brand" : "warn"}>{g.confidence} confidence</Badge>}>
                  <p className="text-sm">{g.reason}</p>
                  <ul className="mt-2 divide-y divide-line text-sm">
                    {g.items.map((i: any, k: number) => (
                      <li key={k} className="flex justify-between py-1">
                        <span>
                          <Badge>{i.side === "out" ? "out" : "in"}</Badge> {i.label} {i.date && <span className="text-xs text-muted">{shortDate(i.date)}</span>}
                        </span>
                        <Money value={i.amount} />
                      </li>
                    ))}
                  </ul>
                  <p className="mt-2 text-xs text-muted">
                    Total out <Money value={g.total_out} /> · in <Money value={g.total_in} /> · unmatched difference <Money value={g.unmatched_difference} />
                  </p>
                  <ul className="mt-1 list-disc pl-4 text-xs text-muted">
                    {g.evidence.map((e: any, k: number) => (
                      <li key={k}>
                        {e.counts ? "Evidence: " : ""}
                        {e.detail}
                      </li>
                    ))}
                  </ul>
                  <p className="mt-2 text-xs">{g.treatment}</p>
                  <div className="mt-3 flex gap-2">
                    {g.confirmable ? (
                      <Button size="sm" onClick={() => act(g.id, "confirm")}>
                        Confirm
                      </Button>
                    ) : (
                      <Link href="/set-aside" className="text-sm font-semibold text-brand">
                        Decide in Money set aside →
                      </Link>
                    )}
                    <Button size="sm" variant="ghost" onClick={() => act(g.id, "reject")}>
                      Not related
                    </Button>
                  </div>
                </Card>
              ))}
            </div>
          </section>
          <div className="grid gap-4 md:grid-cols-2">
            <Card title="Money received, owner unknown">
              {d.unresolved_money.length === 0 && <p className="text-sm text-muted">Nothing waiting.</p>}
              {d.unresolved_money.map((u: any) => (
                <div key={u.fund_id} className="flex justify-between py-1 text-sm">
                  <span>{u.label}</span>
                  <Money value={u.remaining} />
                </div>
              ))}
              <Link href="/set-aside" className="mt-2 inline-block text-sm font-semibold text-brand">
                Open Money set aside →
              </Link>
            </Card>
            <Card title="Still owed to you">
              {d.owed_to_me.length === 0 && <p className="text-sm text-muted">Nobody owes you.</p>}
              {d.owed_to_me.map((p: any) => (
                <div key={p.counterparty_id} className="flex justify-between py-1 text-sm">
                  <span>{p.name}</span>
                  <Money value={p.outstanding} />
                </div>
              ))}
            </Card>
            <Card title="Spending without a category">
              {d.uncategorised_spending.length === 0 && <p className="text-sm text-muted">Everything is categorised.</p>}
              {d.uncategorised_spending.map((u: any) => (
                <div key={u.event_id} className="flex justify-between py-1 text-sm">
                  <span>
                    {shortDate(u.date)} · {u.description}
                  </span>
                  <Money value={u.amount} />
                </div>
              ))}
            </Card>
            <Card title="Statement rows waiting for you">
              {d.statement_rows_needing_decision.length === 0 && <p className="text-sm text-muted">No rows waiting.</p>}
              {d.statement_rows_needing_decision.map((u: any) => (
                <Link key={u.statement_line_id} href={`/imports`} className="flex justify-between py-1 text-sm hover:text-brand">
                  <span>
                    {shortDate(u.date)} · {u.description}
                  </span>
                  <Money value={u.amount} />
                </Link>
              ))}
            </Card>
          </div>
        </div>
      )}
    </>
  );
}
