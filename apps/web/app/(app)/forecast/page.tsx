"use client";

import Link from "next/link";
import { useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { AccountSelect, useAccounts } from "@/components/pickers";
import { Alert, Badge, Button, Card, Field, Input, Money, PageHeader, Row, Select } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";
import { rm, shortDate } from "@/lib/format";

const BASIS_TONE: Record<string, "brand" | "warn" | "info" | "neutral"> = {
  Confirmed: "brand",
  Estimate: "warn",
  "Projected income": "info",
  Hypothetical: "neutral",
};

export default function ForecastPage() {
  const [mode, setMode] = useState<"full" | "minimum">("full");
  const f = useApi<any>(`/forecast?card_payments=${mode}`);
  const u = useApi<any>("/forecast/until-payday");
  const ds = useApi<any>("/forecast/debt-service");
  const d = f.data;

  return (
    <>
      <PageHeader title="Forecast" subtitle="Your next 60 days. Every figure here is a projection, not a guarantee." />
      {u.data && <UntilPayday u={u.data} />}
      {d && (
        <>
          <Card
            className="mt-4"
            title="Projected balance — spendable cash"
            action={
              <Select aria-label="Card payments" value={mode} onChange={(e) => setMode(e.target.value as any)}>
                <option value="full">I pay card bills in full</option>
                <option value="minimum">I pay only the minimum</option>
              </Select>
            }
          >
            <div className="mb-3 grid gap-2 text-sm sm:grid-cols-2">
              <View label="Committed only" v={d.committed} buffer={d.buffer} />
              <View label="With estimates" v={d.with_estimates} buffer={d.buffer} />
            </div>
            <div className="h-64">
              <ResponsiveContainer>
                <LineChart data={d.series.map((p: any) => ({ date: p.date.slice(5), committed: Number(p.committed), estimates: Number(p.with_estimates) }))}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.3} />
                  <XAxis dataKey="date" interval={9} fontSize={11} />
                  <YAxis fontSize={11} width={70} />
                  <Tooltip formatter={(v: any) => rm(String(v))} />
                  <Legend />
                  <ReferenceLine y={Number(d.buffer)} stroke="#b45309" strokeDasharray="4 4" label={{ value: "buffer", fontSize: 10 }} />
                  <Line type="stepAfter" dataKey="committed" name="Committed only" stroke="#0E7053" dot={false} />
                  <Line type="stepAfter" dataKey="estimates" name="With estimates" stroke="#6366f1" dot={false} strokeDasharray="5 3" />
                </LineChart>
              </ResponsiveContainer>
            </div>
            <p className="mt-2 text-xs text-muted">
              Starts from {rm(d.opening_spendable)} spendable. {d.opening_note} Committed only: {d.committed.includes} With estimates: {d.with_estimates.includes}.
            </p>
            {!d.salary.available && (
              <div className="mt-2">
                <Alert tone="info">Salary isn&apos;t projected: {d.salary.sources.map((s: any) => s.reason).join(" ") || "add a salary income source."}</Alert>
              </div>
            )}
            {!d.essentials.available && (
              <div className="mt-2">
                <Alert tone="info">Typical essentials estimate unavailable: {d.essentials.reason}</Alert>
              </div>
            )}
            {d.notes.map((n: string) => (
              <p key={n} className="mt-1 text-xs text-warn">{n}</p>
            ))}
          </Card>
          <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
            <Card title="What's coming">
              <ul className="divide-y divide-line text-sm">
                {d.flows.map((x: any, i: number) => (
                  <li key={i} className="flex items-center justify-between gap-2 py-1.5">
                    <span className="w-16 shrink-0 text-xs text-muted">{shortDate(x.date).replace(/ \d{4}$/, "")}</span>
                    <span className="min-w-0 flex-1 truncate">{x.label}</span>
                    <Badge tone={BASIS_TONE[x.basis] ?? "neutral"}>{x.basis}</Badge>
                    <Money value={x.amount} sign className="w-24 text-right" />
                  </li>
                ))}
                {!d.flows.length && <li className="py-2 text-muted">Nothing scheduled in the next 60 days.</li>}
              </ul>
              {d.essentials.available && (
                <p className="mt-2 text-xs text-muted">
                  Plus typical essentials ≈ {rm(d.essentials.monthly)}/month (Estimate, spread daily; {d.essentials.basis}).
                </p>
              )}
              {d.candidates.length > 0 && (
                <div className="mt-3 rounded-lg border border-line p-2 text-xs">
                  <p className="font-medium">Possible commitments (not counted): {d.candidates_note}</p>
                  {d.candidates.map((c: any) => (
                    <p key={c.label}>
                      {c.label} · {c.typical_amount ? rm(c.typical_amount) : "amount varies"} · {c.cadence ?? "?"} · <Link href="/commitments" className="text-brand">review</Link>
                    </p>
                  ))}
                </div>
              )}
            </Card>
            <div className="space-y-4">
              <Afford />
              <Scenarios />
              {ds.data && (
                <Card title="Debt payments, next 30 days">
                  {Object.entries(ds.data.next_30_days).map(([k, v]: any) => (
                    <Row key={k} label={k === "card" ? "Credit card bills" : k === "loan" ? "Loans" : "BNPL"} value={<Money value={v} />} />
                  ))}
                  <Row label="Total" value={<Money value={ds.data.total} />} strong />
                  <Row label="Share of projected take-home pay" value={ds.data.pct_of_projected_net_salary ? `${ds.data.pct_of_projected_net_salary}%` : "—"} />
                  <p className="mt-1 text-xs text-muted">{ds.data.note}</p>
                </Card>
              )}
            </div>
          </div>
        </>
      )}
    </>
  );
}

function View({ label, v, buffer }: { label: string; v: any; buffer: string }) {
  return (
    <div className="rounded-lg border border-line p-2">
      <p className="font-medium">{label}</p>
      <p>
        Lowest <Money value={v.lowest.balance} /> on {shortDate(v.lowest.date)}
      </p>
      <p className={v.first_below_buffer ? "text-warn" : "text-muted"}>
        {v.first_below_buffer ? `Below your ${rm(buffer)} buffer from ${shortDate(v.first_below_buffer.date)}` : `Stays above your ${rm(buffer)} buffer`}
      </p>
    </div>
  );
}

function UntilPayday({ u }: { u: any }) {
  return (
    <Card title={u.next_payday ? `Until payday (${shortDate(u.next_payday)})` : "Next 60 days"}>
      <div className="grid gap-3 sm:grid-cols-4">
        <div>
          <p className="text-xs text-muted">Safe to spend per day</p>
          <p className="text-2xl font-semibold text-brand">
            <Money value={u.safe_per_day} />
          </p>
          <p className="text-xs text-muted">{u.days_left} days left · Projection</p>
        </div>
        <Row label="Spendable now" value={<Money value={u.spendable_now} />} />
        <Row label="Payments due first" value={<Money value={u.committed_before_payday} />} />
        <Row label="Your buffer" value={<Money value={u.buffer} />} />
      </div>
      {u.shortfall && (
        <div className="mt-2">
          <Alert tone="warn">
            Heads up: your projected balance drops below your buffer on {shortDate(u.shortfall.date)} (<Money value={u.shortfall.projected_balance} />).
          </Alert>
        </div>
      )}
      {u.payday_note && <p className="mt-2 text-xs text-muted">{u.payday_note}</p>}
      <p className="mt-2 text-xs text-muted">{u.note}</p>
    </Card>
  );
}

function Afford() {
  const accounts = useAccounts();
  const [f, setF] = useState<any>({ amount: "", method: "cash", account_id: "", instalments: "" });
  const [out, setOut] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const check = async () => {
    setErr(null);
    try {
      const body: any = { amount: f.amount, method: f.method };
      if (f.method === "card" || f.method === "epp") body.account_id = f.account_id || null;
      if (f.method === "epp" || f.method === "bnpl") body.instalments = Number(f.instalments) || (f.method === "bnpl" ? 3 : null);
      setOut(await api("/forecast/afford", { method: "POST", body }));
    } catch (x) {
      setErr((x as ApiError).problem.detail);
    }
  };
  const e = out?.effects;
  return (
    <Card title="Can I afford this?">
      <div className="grid gap-2 sm:grid-cols-2">
        <Field label="Amount (RM)">
          <Input aria-label="Amount" inputMode="decimal" value={f.amount} onChange={(x) => setF({ ...f, amount: x.target.value })} />
        </Field>
        <Field label="Pay with">
          <Select aria-label="Pay with" value={f.method} onChange={(x) => setF({ ...f, method: x.target.value })}>
            <option value="cash">Bank / cash / eWallet</option>
            <option value="card">Credit card</option>
            <option value="epp">Card instalment plan (EPP)</option>
            <option value="bnpl">Buy now pay later</option>
          </Select>
        </Field>
        {(f.method === "card" || f.method === "epp") && (
          <Field label="Card">
            <AccountSelect accounts={accounts.data} kinds={["credit_card"]} value={f.account_id} onChange={(v) => setF({ ...f, account_id: v })} />
          </Field>
        )}
        {(f.method === "epp" || f.method === "bnpl") && (
          <Field label="Instalments">
            <Input aria-label="Instalments" inputMode="numeric" value={f.instalments} placeholder={f.method === "bnpl" ? "3" : "6"} onChange={(x) => setF({ ...f, instalments: x.target.value })} />
          </Field>
        )}
      </div>
      <div className="mt-2">
        <Button disabled={!f.amount} onClick={check}>
          Check
        </Button>
      </div>
      {err && <div className="mt-2"><Alert tone="danger">{err}</Alert></div>}
      {out && (
        <div className="mt-3 space-y-1 text-sm">
          <Alert tone={out.verdict === "fits" ? "brand" : out.verdict === "tight" ? "warn" : "danger"}>{out.verdict_text}</Alert>
          <Row label="Cash now" value={<Money value={e.liquid_cash_now} sign />} />
          {e.available_credit && (
            <Row
              label="Available credit"
              value={e.available_credit.after !== null ? <>{rm(e.available_credit.before)} → {rm(e.available_credit.after)}{e.available_credit.over_limit ? " (over limit)" : ""}</> : "limit not set"}
            />
          )}
          {e.liabilities.map((l: any) => <Row key={l.account} label={`${l.account} — you'd owe`} value={<Money value={l.change} sign />} />)}
          {e.upcoming_repayments.length > 0 && (
            <Row label="Repayments" value={e.upcoming_repayments.map((r: any) => `${rm(r.amount)} ${shortDate(r.date).replace(/ \d{4}$/, "")}`).join(" · ")} />
          )}
          <Row label="Lowest balance (committed)" value={<>{rm(out.forecast_before.committed_lowest.balance)} → {rm(out.forecast_after.committed_lowest.balance)}</>} />
          <Row label="Lowest balance (with estimates)" value={<>{rm(out.forecast_before.with_estimates_lowest.balance)} → {rm(out.forecast_after.with_estimates_lowest.balance)}</>} />
          {e.interest_note && <p className="text-xs text-muted">{e.interest_note}</p>}
          <p className="text-xs text-muted">{out.note}</p>
        </div>
      )}
    </Card>
  );
}

const SCENARIOS: [string, string][] = [
  ["pay_cards_in_full", "Pay every card bill in full"],
  ["pay_minimum_only", "Pay only card minimums"],
  ["extra_debt_payment", "Put extra money towards debt"],
  ["cut_discretionary", "Cut discretionary spending"],
];

function Scenarios() {
  const [kind, setKind] = useState("pay_minimum_only");
  const [amount, setAmount] = useState("500");
  const [pct, setPct] = useState("20");
  const [out, setOut] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const go = async () => {
    setErr(null);
    try {
      const params = kind === "extra_debt_payment" ? { amount } : kind === "cut_discretionary" ? { pct: Number(pct) } : {};
      setOut(await api("/scenarios", { method: "POST", body: { kind, params } }));
    } catch (x) {
      setErr((x as ApiError).problem.detail);
    }
  };
  return (
    <Card title="What if…" action={<Badge tone="neutral">Simulation</Badge>}>
      <div className="flex flex-wrap items-end gap-2">
        <Field label="Scenario">
          <Select aria-label="Scenario" value={kind} onChange={(e) => { setKind(e.target.value); setOut(null); }}>
            {SCENARIOS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </Select>
        </Field>
        {kind === "extra_debt_payment" && <Field label="Amount (RM)"><Input aria-label="Extra amount" value={amount} onChange={(e) => setAmount(e.target.value)} /></Field>}
        {kind === "cut_discretionary" && <Field label="Cut by %"><Input aria-label="Cut percent" value={pct} onChange={(e) => setPct(e.target.value)} /></Field>}
        <Button onClick={go}>Run</Button>
      </div>
      {err && <div className="mt-2"><Alert tone="danger">{err}</Alert></div>}
      {out && (
        <div className="mt-3 space-y-1 text-sm">
          <Row label="End balance (committed only)" value={<>{rm(out.baseline.committed.end)} → {rm(out.scenario.committed.end)}</>} />
          <Row label="Lowest (committed only)" value={<>{rm(out.baseline.committed.lowest.balance)} → {rm(out.scenario.committed.lowest.balance)}</>} />
          <Row label="Lowest (with estimates)" value={<>{rm(out.baseline.with_estimates.lowest.balance)} → {rm(out.scenario.with_estimates.lowest.balance)}</>} />
          {out.debt?.card_debt_left_at_end && <Row label="Card debt left after 60 days" value={<>{rm(out.debt.card_debt_left_if_paid_in_full)} (full) vs {rm(out.debt.card_debt_left_at_end)} (minimum)</>} strong />}
          {out.debt?.interest_note && <p className="text-xs text-warn">{out.debt.interest_note}</p>}
          {out.debt?.estimated_cash_kept_60_days && <Row label="Cash kept over 60 days" value={<>{rm(out.debt.estimated_cash_kept_60_days)} <Badge tone="warn">Estimate</Badge></>} />}
          {out.notes.map((n: string) => <p key={n} className="text-xs text-muted">{n}</p>)}
          <p className="text-xs text-muted">{out.scenario.committed.confidence} {out.label}.</p>
        </div>
      )}
    </Card>
  );
}

