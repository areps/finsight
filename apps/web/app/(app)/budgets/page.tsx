"use client";

import { useState } from "react";
import { AccountSelect, useAccounts } from "@/components/pickers";
import { Alert, Badge, Button, Card, Field, Input, Money, PageHeader, Row, Select } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";
import { rm, shortDate } from "@/lib/format";

const CATS: [string, string][] = [
  ["5100", "Food & drink (all)"], ["5110", "  Food & dining"], ["5120", "  Coffee & beverages"], ["5130", "  Groceries"], ["5140", "  Food delivery"],
  ["5200", "Shopping (all)"], ["5210", "  Shopping"], ["5220", "  Clothing"], ["5230", "  Electronics"],
  ["5300", "Transport (all)"], ["5320", "  Petrol"], ["5330", "  Toll"], ["5340", "  Parking"],
  ["5400", "Lifestyle & home (all)"], ["5410", "  Entertainment"], ["5430", "  Travel"], ["5440", "  Personal care"], ["5480", "  Housing & utilities"], ["5490", "  Subscriptions"],
  ["5500", "Family & other (all)"],
];

export default function BudgetsPage() {
  const b = useApi<any>("/budgets");
  const g = useApi<any[]>("/goals");
  const [err, setErr] = useState<string | null>(null);
  const run = async (fn: () => Promise<any>) => {
    setErr(null);
    try {
      await fn();
      b.reload();
      g.reload();
    } catch (x) {
      setErr((x as ApiError).problem.detail);
    }
  };
  return (
    <>
      <PageHeader title="Budgets & goals" subtitle="Budgets count your own share of spending, once, when you buy — card repayments, transfers, reloads and paybacks never count." />
      {err && <div className="mb-4"><Alert tone="danger">{err}</Alert></div>}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <div className="space-y-4">
          {(b.data?.budgets ?? []).map((x: any) => (
            <Card key={x.id} title={`${x.category}${x.includes_subcategories ? " (incl. subcategories)" : ""}`} action={<Badge tone="neutral">{x.period_kind === "salary_cycle" ? "salary cycle" : "month"}</Badge>}>
              {x.unavailable ? (
                <p className="text-sm text-muted">{x.unavailable}</p>
              ) : (
                <>
                  <div className="h-2 overflow-hidden rounded bg-surface-2">
                    <div className={x.overspent ? "h-2 bg-danger" : x.pct >= 90 ? "h-2 bg-warn" : "h-2 bg-brand"} style={{ width: `${Math.min(100, Number(x.pct))}%` }} />
                  </div>
                  <div className="mt-2 grid grid-cols-2 gap-x-6 text-sm">
                    <Row label="Spent" value={<>{rm(x.spent)} of {rm(x.budget)} ({x.pct}%)</>} strong />
                    <Row label="Remaining" value={<Money value={x.remaining} />} />
                    <Row label="Commitments (bills, subscriptions)" value={<Money value={x.committed} />} />
                    <Row label="Everything else" value={<Money value={x.discretionary} />} />
                    {x.projected_period_end && <Row label={`By ${shortDate(x.period.end)}`} value={<>{rm(x.projected_period_end)} <Badge tone="warn">Estimate</Badge></>} />}
                  </div>
                  {x.subcategories.length > 0 && (
                    <p className="mt-1 text-xs text-muted">{x.subcategories.map((s: any) => `${s.name} ${rm(s.spent)}`).join(" · ")}</p>
                  )}
                  <div className="mt-2">
                    <Button size="sm" variant="ghost" onClick={() => run(() => api(`/budgets/${x.id}`, { method: "DELETE" }))}>
                      Remove
                    </Button>
                  </div>
                </>
              )}
            </Card>
          ))}
          <AddBudget run={run} suggestions={b.data?.suggestions} />
        </div>
        <div className="space-y-4">
          {(g.data ?? []).map((x: any) => (
            <Card key={x.id} title={x.name} action={<Badge tone="brand">{x.pct}%</Badge>}>
              <Row label="Saved so far" value={<>{rm(x.current)} of {rm(x.target)}</>} strong />
              <Row label="Still to go" value={<Money value={x.remaining} />} />
              {x.needed_per_month && <Row label={`Per month to reach it by ${shortDate(x.target_date)}`} value={<Money value={x.needed_per_month} />} />}
              <Row label="Moved in this month" value={<Money value={x.moved_in_this_month} />} />
              {x.goals_sharing_source > 1 && (
                <p className="text-xs text-muted">
                  Shares {rm(x.available_in_source)} with {x.goals_sharing_source - 1} other goal(s){x.allocated_amount ? ` — allocated ${rm(x.allocated_amount)}` : " — gets an equal share of what isn't allocated"}.
                </p>
              )}
              {x.warning && <Alert tone="warn">{x.warning}</Alert>}
              <p className="mt-1 text-xs text-muted">{x.note}</p>
              <Button size="sm" variant="ghost" onClick={() => run(() => api(`/goals/${x.id}/close`, { method: "POST" }))}>
                Close goal
              </Button>
            </Card>
          ))}
          <AddGoal run={run} />
        </div>
      </div>
    </>
  );
}

function AddBudget({ run, suggestions }: { run: (fn: () => Promise<any>) => void; suggestions: any }) {
  const [f, setF] = useState({ category_code: "5100", amount: "", period_kind: "calendar" });
  return (
    <Card title="Add or change a budget">
      <div className="grid gap-2 sm:grid-cols-3">
        <Field label="Category">
          <Select aria-label="Budget category" value={f.category_code} onChange={(e) => setF({ ...f, category_code: e.target.value })}>
            {CATS.map(([c, n]) => <option key={c} value={c}>{n}</option>)}
          </Select>
        </Field>
        <Field label="Amount (RM)">
          <Input aria-label="Budget amount" inputMode="decimal" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} />
        </Field>
        <Field label="Period">
          <Select aria-label="Budget period" value={f.period_kind} onChange={(e) => setF({ ...f, period_kind: e.target.value })}>
            <option value="calendar">Calendar month</option>
            <option value="salary_cycle">Payday to payday</option>
          </Select>
        </Field>
      </div>
      <Button className="mt-2" disabled={!f.amount} onClick={() => run(() => api("/budgets", { method: "PUT", body: f }))}>
        Save budget
      </Button>
      {suggestions?.available && suggestions.items.length > 0 && (
        <div className="mt-3 text-sm">
          <p className="text-xs text-muted">Suggestions from your own spending ({suggestions.basis}) — use one if it fits:</p>
          {suggestions.items.map((s: any) => (
            <button key={s.category_code} className="mr-2 mt-1 rounded border border-line px-2 py-0.5 text-xs hover:bg-surface-2" onClick={() => setF({ ...f, category_code: s.category_code, amount: s.suggested })}>
              {s.category} {rm(s.suggested)}
            </button>
          ))}
        </div>
      )}
      {suggestions && !suggestions.available && <p className="mt-2 text-xs text-muted">Suggestions: {suggestions.reason}</p>}
    </Card>
  );
}

function AddGoal({ run }: { run: (fn: () => Promise<any>) => void }) {
  const accounts = useAccounts();
  const funds = useApi<any[]>("/funds");
  const [f, setF] = useState<any>({ name: "", target_amount: "", target_date: "", link: "account", account_id: "", fund_id: "", allocated_amount: "" });
  const save = () => {
    const body: any = { name: f.name, target_amount: f.target_amount, target_date: f.target_date || null, allocated_amount: f.allocated_amount || null };
    if (f.link === "account") body.account_id = f.account_id || null;
    else body.fund_id = f.fund_id || null;
    run(() => api("/goals", { method: "POST", body }));
  };
  return (
    <Card title="New savings goal">
      <div className="grid gap-2 sm:grid-cols-2">
        <Field label="Name"><Input aria-label="Goal name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="Target (RM)"><Input aria-label="Goal target" inputMode="decimal" value={f.target_amount} onChange={(e) => setF({ ...f, target_amount: e.target.value })} /></Field>
        <Field label="By (optional)"><Input type="date" value={f.target_date} onChange={(e) => setF({ ...f, target_date: e.target.value })} /></Field>
        <Field label="Track">
          <Select value={f.link} onChange={(e) => setF({ ...f, link: e.target.value })}>
            <option value="account">A savings account</option>
            <option value="fund">Money I set aside</option>
          </Select>
        </Field>
        {f.link === "account" ? (
          <Field label="Account"><AccountSelect accounts={accounts.data} kinds={["bank", "cash", "ewallet"]} value={f.account_id} onChange={(v) => setF({ ...f, account_id: v })} /></Field>
        ) : (
          <Field label="Set-aside money">
            <Select value={f.fund_id} onChange={(e) => setF({ ...f, fund_id: e.target.value })}>
              <option value="">Choose…</option>
              {(funds.data ?? []).filter((x) => x.kind === "owned_earmark").map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}
            </Select>
          </Field>
        )}
      </div>
      <Field label="Part of that money for this goal (optional)" hint="Leave empty to share whatever isn't allocated to other goals.">
        <Input aria-label="Goal allocation" inputMode="decimal" value={f.allocated_amount} onChange={(e) => setF({ ...f, allocated_amount: e.target.value })} />
      </Field>
      <Button className="mt-2" disabled={!f.name || !f.target_amount} onClick={save}>Create goal</Button>
      <p className="mt-1 text-xs text-muted">A goal only tracks money that's already yours — it never moves money or changes your net worth.</p>
    </Card>
  );
}
