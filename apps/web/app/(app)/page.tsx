"use client";

import { ArrowRight, Info } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Badge, Card, Empty, Money, PageHeader, Row, Stat } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { isZero, monthISO, rm, shortDate } from "@/lib/format";

export default function Dashboard() {
  const pos = useApi<any>("/reports/position");
  const dq = useApi<any>("/data/completeness");
  const [anchor] = useState(monthISO());
  const period = useApi<any>(`/reports/period?anchor=${anchor}`);
  const onboarding = useApi<any>("/onboarding");
  const upcoming = useApi<any[]>("/commitments/upcoming?days=30");
  const cards = useApi<any[]>("/cards");
  const funds = useApi<any[]>("/funds");
  const payday = useApi<any>("/forecast/until-payday");
  const health = useApi<any>("/health-metrics");
  const alertsQ = useApi<any[]>("/alerts");

  const p = pos.data;
  const r = period.data;
  if (!p) return <div className="text-sm text-muted">Loading your money…</div>;
  const nw = p.net_worth;
  const steps = onboarding.data?.steps ?? [];
  const setupOpen = steps.some((s: any) => s.step !== "done" && s.status === "pending");
  const unresolved = (funds.data ?? []).filter((f) => f.kind === "unresolved");

  return (
    <>
      <PageHeader title="My money" subtitle={`As of ${shortDate(p.as_of)}`} />

      {setupOpen && (
        <Card className="mb-5 border-brand/40 bg-brand-soft/40">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="font-semibold">Finish setting up Finsight</p>
              <p className="text-sm text-muted">Add your accounts, cards and salary. Every step is optional.</p>
            </div>
            <Link href="/setup" className="inline-flex items-center gap-1 text-sm font-semibold text-brand">
              Continue setup <ArrowRight size={16} />
            </Link>
          </div>
        </Card>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Spendable" value={p.spendable_cash} tone="brand" hint="Free to use right now" />
        <Stat
          label="Cash & bank"
          value={p.cash_and_bank}
          hint={
            dq.data && dq.data.accounts.length
              ? `${dq.data.verified} of ${dq.data.accounts.length} accounts statement-verified`
              : "All bank, cash & eWallet balances"
          }
        />
        <Stat label="Credit cards" value={p.card_outstanding} hint="Owed now (Finsight)" />
        <Stat
          label="Net worth"
          value={nw.amount}
          badge={nw.provisional ? <Badge tone="warn">Provisional</Badge> : undefined}
          hint={nw.provisional ? `Between ${rm(nw.range[0])} and ${rm(nw.range[1])}` : "Own minus owe"}
        />
      </div>

      {(alertsQ.data ?? []).length > 0 && (
        <Card className="mt-3" title="Heads up">
          <ul className="space-y-1.5 text-sm">
            {(alertsQ.data ?? []).map((a: any) => (
              <li key={a.id} className="flex items-start justify-between gap-3">
                <Link href={a.link ?? "/"} className={a.severity === "high" ? "text-danger" : a.severity === "medium" ? "text-warn" : ""}>
                  {a.new && <Badge tone="info">new</Badge>} {a.message}
                </Link>
                <button
                  className="shrink-0 text-xs text-muted hover:underline"
                  onClick={async () => {
                    await api(`/alerts/${a.id}/dismiss`, { method: "POST" });
                    alertsQ.reload();
                  }}
                >
                  dismiss
                </button>
              </li>
            ))}
          </ul>
        </Card>
      )}
      {payday.data && (
        <Card className="mt-3">
          <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
            <div>
              <span className="font-medium">{payday.data.next_payday ? `Until payday (${shortDate(payday.data.next_payday)}): ` : "Next 60 days: "}</span>
              safe to spend <span className="num font-semibold text-brand">{rm(payday.data.safe_per_day)}</span>/day · {rm(payday.data.committed_before_payday)} due first · keeps your{" "}
              {rm(payday.data.buffer)} buffer <Badge tone="neutral">Projection</Badge>
              {payday.data.shortfall && <p className="mt-1 text-warn">Projected to dip below your buffer on {shortDate(payday.data.shortfall.date)}.</p>}
            </div>
            <Link href="/forecast" className="text-sm font-semibold text-brand">
              Forecast & “can I afford it?” →
            </Link>
          </div>
        </Card>
      )}
      {health.data?.metrics && (
        <Card className="mt-3" title="Health">
          <div className="grid grid-cols-2 gap-x-6 text-sm lg:grid-cols-3">
            <Row label="Liquid net position" value={<Money value={health.data.metrics.liquid_net_position} />} />
            <Row label="Spendable after buffer" value={<Money value={health.data.metrics.spendable_after_buffer} />} />
            <Row label="Card spending backed by cash" value={health.data.metrics.credit_float_coverage_pct ? `${health.data.metrics.credit_float_coverage_pct}%` : "—"} />
            <Row label="Unfunded card exposure" value={<Money value={health.data.metrics.unfunded_card_exposure} />} />
            <Row label="Debt payments vs take-home" value={health.data.metrics.debt_service_pct_of_salary ? `${health.data.metrics.debt_service_pct_of_salary}%` : "—"} />
            <Row label="Months of essentials covered" value={health.data.metrics.months_of_essentials_covered ?? "—"} />
          </div>
          <p className="mt-2 text-xs text-muted">{health.data.note}</p>
        </Card>
      )}

      {p.net_worth_with_estimates && (
        <Card className="mt-3">
          <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
            <div>
              <span className="font-medium">Net worth including estimated property / ASB values: </span>
              <span className="num font-semibold">{rm(p.net_worth_with_estimates.amount)}</span> <Badge tone="warn">Estimate</Badge>
              <p className="mt-1 text-xs text-muted">
                {p.estimated_assets.map((a: any) => `${a.asset}: value ${rm(a.estimated_value)} (as of ${shortDate(a.value_as_of)}), equity ${rm(a.equity)}`).join(" · ")}. Not cash, never
                spendable; the figure above uses recorded amounts.
              </p>
            </div>
            <Link href="/loans" className="text-sm font-semibold text-brand">
              Loans & assets →
            </Link>
          </div>
        </Card>
      )}

      {(unresolved.length > 0 || !isZero(p.set_aside.held_for_others) || !isZero(p.set_aside.owned_earmarks) || !isZero(nw.awaiting_allocation_amount)) && (
        <Card className="mt-3">
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
            {unresolved.map((f) => (
              <Link key={f.id} href="/set-aside" className="inline-flex items-center gap-2 font-medium text-warn">
                <Info size={16} /> {rm(f.cash_balance)} — {f.label}: not sure whose money this is → Review
              </Link>
            ))}
            {!isZero(p.set_aside.held_for_others) && (
              <span className="text-muted">
                Holding for others <Money value={p.set_aside.held_for_others} className="font-semibold text-ink" />
              </span>
            )}
            {!isZero(p.set_aside.owned_earmarks) && (
              <span className="text-muted">
                My money set aside <Money value={p.set_aside.owned_earmarks} className="font-semibold text-ink" />
              </span>
            )}
            {!isZero(nw.awaiting_allocation_amount) && (
              <Link href="/loans" className="inline-flex items-center gap-2 font-medium text-warn">
                <Info size={16} /> {rm(nw.awaiting_allocation_amount)} loan payment waiting for split → Add breakdown
              </Link>
            )}
          </div>
        </Card>
      )}

      <div className="mt-5 grid gap-4 lg:grid-cols-3">
        <Card title="This month" className="lg:col-span-2">
          {r ? (
            <div className="grid gap-6 sm:grid-cols-2">
              <div>
                <Row label="Take-home pay" value={<Money value={r.income.take_home} />} />
                {!isZero(r.income.gross_known) && <Row label="Gross salary (from payslips)" value={<Money value={r.income.gross_known} />} />}
                <Row label={<span className="font-semibold text-ink">Your actual spending</span>} value={<Money value={r.personal_spending_total} className="font-semibold" />} />
                <Row label="Total paid at shops" value={<Money value={r.gross_merchant_spending.total} />} />
                {!isZero(r.reimbursements.reimbursable) && <Row label="…of which others will pay back" value={<Money value={r.reimbursements.reimbursable} />} />}
                <div className="my-2 border-t border-line" />
                <Row label="Debt payments" value={<Money value={r.debt_service_total} />} />
                <Row label="Money out of your bank" value={<Money value={r.bank_cash_out} />} />
                <Row label="Statutory & tax (EPF excluded)" value={<Money value={r.statutory_total} />} />
                <Row label="Interest, profit & fees" value={<Money value={r.financing_costs_total} />} />
                <details className="mt-2 text-xs text-muted">
                  <summary className="cursor-pointer">Why are these different?</summary>
                  <p className="mt-1">
                    Spending counts what you consumed, when you bought it. Card top-ups, transfers, card bills and loan
                    principal are not spending. Money out of your bank only counts cash that actually left — a Netflix charge on your card
                    leaves your bank when you pay the card bill.
                  </p>
                </details>
              </div>
              <div>
                <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Top categories</h3>
                {r.personal_spending_by_category.length === 0 ? (
                  <p className="text-sm text-muted">No spending recorded yet this month.</p>
                ) : (
                  <ul className="space-y-2">
                    {r.personal_spending_by_category.slice(0, 6).map((c: any) => (
                      <CategoryBar key={c.code} name={c.name} amount={c.amount} total={r.personal_spending_total} />
                    ))}
                  </ul>
                )}
              </div>
            </div>
          ) : (
            <p className="text-sm text-muted">Loading…</p>
          )}
        </Card>

        <Card title="Coming up (30 days)" action={<Link href="/commitments" className="text-xs font-semibold text-brand">All</Link>}>
          {(cards.data ?? [])
            .filter((c) => c.latest_cycle && !isZero(c.latest_cycle.remaining_due) && c.latest_cycle.days_to_due >= 0)
            .map((c) => (
              <div key={c.id} className="flex items-center justify-between border-b border-line py-2 text-sm last:border-0">
                <div>
                  <p className="font-medium">{c.nickname}</p>
                  <p className="text-xs text-muted">
                    Due {shortDate(c.latest_cycle.due_date)} · minimum left <Money value={c.latest_cycle.remaining_minimum_due} />
                  </p>
                </div>
                <Money value={c.latest_cycle.remaining_due} className="font-semibold" />
              </div>
            ))}
          {(upcoming.data ?? []).slice(0, 6).map((u) => (
            <div key={u.commitment_id + u.due_date} className="flex items-center justify-between border-b border-line py-2 text-sm last:border-0">
              <div>
                <p className="font-medium">{u.label}</p>
                <p className="text-xs text-muted">
                  {shortDate(u.due_date)} · {u.how_paid}
                </p>
              </div>
              <Money value={u.expected_amount} />
            </div>
          ))}
          {!upcoming.data?.length && !(cards.data ?? []).some((c) => c.latest_cycle) && (
            <p className="text-sm text-muted">Add card statements and commitments to see what's due.</p>
          )}
        </Card>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card title="What I owe">
          <Row label="Credit cards" value={<Money value={p.card_outstanding} />} />
          <Row label="All debts" value={<Money value={p.debts} />} />
          <Row label="Holding for others" value={<Money value={p.holding_for_others} />} />
        </Card>
        <Card title="Owed to me & retirement">
          <Row label={<Link href="/reimbursements" className="hover:underline">Someone still owes me</Link>} value={<Money value={p.someone_owes_me} />} />
          <Row
            label={
              <span>
                EPF {p.retirement_epf.verified ? <Badge tone="brand">verified</Badge> : <Badge>unverified</Badge>}
              </span>
            }
            value={<Money value={p.retirement_epf.amount} />}
          />
        </Card>
        <Card title="Data completeness">
          {p.completeness.length === 0 ? (
            <p className="text-sm text-muted">Looking good. Keep recording transactions to stay accurate.</p>
          ) : (
            <ul className="space-y-2 text-sm">
              {p.completeness.map((c: any) => (
                <li key={c.key}>
                  <Link href={c.action.startsWith("/accounts/new") ? "/accounts" : c.action} className="text-brand hover:underline">
                    {c.message}
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      {p.cash_and_bank === "0.00" && p.debts === "0.00" && (
        <div className="mt-6">
          <Empty title="Nothing here yet" action={<Link href="/setup" className="font-semibold text-brand">Start guided setup</Link>}>
            Add your bank accounts, eWallets and cards to see your real money.
          </Empty>
        </div>
      )}
    </>
  );
}

function CategoryBar({ name, amount, total }: { name: string; amount: string; total: string }) {
  // width is visual only; amounts shown are the API's strings
  const pct = Math.max(4, Math.min(100, (Number(amount) / Math.max(Number(total), 0.01)) * 100));
  return (
    <li>
      <div className="flex justify-between text-sm">
        <span>{name}</span>
        <Money value={amount} />
      </div>
      <div className="mt-1 h-1.5 rounded-full bg-surface-2">
        <div className="h-1.5 rounded-full bg-brand" style={{ width: `${pct}%` }} />
      </div>
    </li>
  );
}
