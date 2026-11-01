"use client";

import { useState } from "react";
import { AccountSelect, CategorySelect, useAccounts } from "@/components/pickers";
import { Alert, Badge, Button, Card, Empty, Field, Input, Modal, Money, MoneyInput, PageHeader, Row, Select } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";
import { shortDate, todayISO } from "@/lib/format";

const KINDS = [
  ["subscription", "Subscription (Netflix, Spotify…)"],
  ["recurring_bill", "Bill (Maxis, TNB, Unifi…)"],
  ["insurance", "Insurance / takaful"],
  ["bank_financing", "Loan instalment (housing, ASBF…)"],
  ["non_bank_financing", "Non-bank loan (SLoan…)"],
  ["bnpl_plan", "BNPL plan (Atome, SPayLater…)"],
  ["card_instalment", "Card instalment (EPP / IPP)"],
  ["payroll_deduction", "Deducted from salary (PTPTN…)"],
  ["other_scheduled", "Other scheduled payment"],
];
const GROUP_LABEL: Record<string, string> = { subscriptions: "Subscriptions", bills: "Bills", loans_instalments: "Loans & instalments", other: "Other" };
const CADENCE: Record<string, string> = { weekly: "weekly", fortnightly: "every 2 weeks", monthly: "monthly", quarterly: "quarterly", annual: "yearly" };

export default function Commitments() {
  const s = useApi<any>("/commitments");
  const accounts = useAccounts();
  const [add, setAdd] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const d = s.data;
  return (
    <>
      <PageHeader title="Commitments & subscriptions" subtitle="Regular payments you've committed to. These are plans — they never add to your spending by themselves." action={<Button onClick={() => setAdd(true)}>Add commitment</Button>} />
      <Discovered accounts={accounts.data} onChanged={s.reload} />
      {d && (
        <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Card>
            <Row label="Total per month" value={<Money value={d.total_monthly} className="font-bold" />} />
          </Card>
          {Object.entries(d.monthly_totals).map(([k, v]: any) => (
            <Card key={k}>
              <Row label={GROUP_LABEL[k]} value={<Money value={v} />} />
            </Card>
          ))}
        </div>
      )}
      {d && d.items.length === 0 && <Empty title="No commitments yet">Add subscriptions, bills and instalments so Finsight can show what's coming up. Finsight also looks for them in your statements and shows what it finds above, for you to confirm.</Empty>}
      <div className="grid gap-3 md:grid-cols-2">
        {(d?.items ?? []).map((c: any) => (
          <button key={c.id} onClick={() => setOpen(c.id)} className="rounded-xl border border-line bg-surface p-4 text-left hover:border-brand">
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="font-semibold">{c.label}</p>
                <p className="text-xs text-muted">
                  {CADENCE[c.cadence]} · {c.settlement_path === "via_card" ? "on card — paid via card bill" : c.settlement_path === "payroll_deduction" ? "from salary" : "from bank / eWallet"}
                </p>
              </div>
              <div className="text-right">
                {c.amount_kind === "variable" ? (
                  <span className="text-sm num">
                    <Money value={c.amount_min} />–<Money value={c.amount_max} />
                  </span>
                ) : (
                  <Money value={c.expected_amount} className="font-semibold" />
                )}
                <p className="text-xs text-muted">≈ <Money value={c.monthly_equivalent} />/mo</p>
              </div>
            </div>
            <div className="mt-2 flex flex-wrap gap-2 text-xs">
              <Badge tone={c.status === "active" ? "brand" : "neutral"}>{c.status}</Badge>
              {c.next_due && <span className="text-muted">Next: {shortDate(c.next_due.date)}</span>}
              {c.total_payments && (
                <span className="text-muted">
                  {c.payments_made}/{c.total_payments} paid
                </span>
              )}
            </div>
          </button>
        ))}
      </div>
      <Modal open={add} onClose={() => setAdd(false)} title="Add commitment">
        <CommitmentForm accounts={accounts.data} onDone={() => { setAdd(false); s.reload(); }} />
      </Modal>
      <Modal open={!!open} onClose={() => setOpen(null)} title="Commitment" wide>
        {open && <CommitmentDetail id={open} onChanged={s.reload} />}
      </Modal>
    </>
  );
}

function CommitmentForm({ accounts, onDone }: { accounts: any; onDone: () => void }) {
  const [f, setF] = useState<any>({ kind: "subscription", cadence: "monthly", amount_kind: "fixed", start_date: todayISO(), settlement_path: "direct_cash" });
  const [err, setErr] = useState<string | null>(null);
  function pickAccount(id: string) {
    const a = accounts?.find((x: any) => x.id === id);
    const path = a?.kind === "credit_card" ? "via_card" : a?.kind === "ewallet" ? "via_ewallet" : "direct_cash";
    setF({ ...f, funding_account_id: id, settlement_path: f.settlement_path === "payroll_deduction" ? "payroll_deduction" : path });
  }
  async function submit() {
    try {
      await api("/commitments", {
        method: "POST",
        body: {
          ...f,
          due_day: f.due_day ? Number(f.due_day) : undefined,
          total_payments: f.total_payments ? Number(f.total_payments) : undefined,
          expected_amount: f.amount_kind === "fixed" ? f.expected_amount : undefined,
          amount_min: f.amount_kind === "variable" ? f.amount_min : undefined,
          amount_max: f.amount_kind === "variable" ? f.amount_max : undefined,
          funding_account_id: f.settlement_path === "payroll_deduction" ? undefined : f.funding_account_id,
          end_date: f.end_date || undefined,
          provider: f.provider || undefined,
          category_code: f.category_code || undefined,
        },
      });
      onDone();
    } catch (e) {
      const p = (e as ApiError).problem;
      setErr(p.errors?.length ? p.errors.map((x) => x.message).join(" · ") : p.detail);
    }
  }
  return (
    <div className="space-y-3">
      <Field label="Type">
        <Select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value, settlement_path: e.target.value === "payroll_deduction" ? "payroll_deduction" : f.settlement_path === "payroll_deduction" ? "direct_cash" : f.settlement_path })}>
          {KINDS.map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </Select>
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Name">
          <Input value={f.label || ""} onChange={(e) => setF({ ...f, label: e.target.value })} placeholder="Netflix Premium" />
        </Field>
        <Field label="Provider">
          <Input value={f.provider || ""} onChange={(e) => setF({ ...f, provider: e.target.value })} placeholder="Netflix" />
        </Field>
      </div>
      {f.kind !== "payroll_deduction" && (
        <Field label="Paid with" hint="A card means it's paid when you pay the card bill — never counted twice">
          <AccountSelect accounts={accounts} kinds={["bank", "ewallet", "cash", "credit_card"]} value={f.funding_account_id || ""} onChange={pickAccount} />
        </Field>
      )}
      <div className="grid grid-cols-3 gap-3">
        <Field label="How often">
          <Select value={f.cadence} onChange={(e) => setF({ ...f, cadence: e.target.value })}>
            {Object.entries(CADENCE).map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Day of month">
          <Input inputMode="numeric" value={f.due_day || ""} onChange={(e) => setF({ ...f, due_day: e.target.value.replace(/\D/g, "") })} />
        </Field>
        <Field label="Starts">
          <Input type="date" value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value })} />
        </Field>
      </div>
      <Field label="Amount">
        <Select value={f.amount_kind} onChange={(e) => setF({ ...f, amount_kind: e.target.value })}>
          <option value="fixed">Same every time</option>
          <option value="variable">Varies (e.g. electricity)</option>
        </Select>
      </Field>
      {f.amount_kind === "fixed" ? (
        <MoneyInput value={f.expected_amount || ""} onChange={(v) => setF({ ...f, expected_amount: v })} />
      ) : (
        <div className="grid grid-cols-2 gap-3">
          <Field label="Usually at least">
            <MoneyInput value={f.amount_min || ""} onChange={(v) => setF({ ...f, amount_min: v })} />
          </Field>
          <Field label="Usually at most">
            <MoneyInput value={f.amount_max || ""} onChange={(v) => setF({ ...f, amount_max: v })} />
          </Field>
        </div>
      )}
      <div className="grid grid-cols-2 gap-3">
        <Field label="Number of payments (instalments)" hint="Only if you know it">
          <Input inputMode="numeric" value={f.total_payments || ""} onChange={(e) => setF({ ...f, total_payments: e.target.value.replace(/\D/g, "") })} />
        </Field>
        <Field label="Ends (optional)">
          <Input type="date" value={f.end_date || ""} onChange={(e) => setF({ ...f, end_date: e.target.value })} />
        </Field>
      </div>
      {["subscription", "recurring_bill", "insurance", "other_scheduled"].includes(f.kind) && (
        <Field label="Spending category">
          <CategorySelect value={f.category_code || ""} onChange={(v) => setF({ ...f, category_code: v })} />
        </Field>
      )}
      {err && <Alert tone="danger">{err}</Alert>}
      <Button className="w-full" onClick={submit}>
        Save
      </Button>
    </div>
  );
}

function CommitmentDetail({ id, onChanged }: { id: string; onChanged: () => void }) {
  const c = useApi<any>(`/commitments/${id}`);
  const tx = useApi<any[]>("/transactions?limit=60");
  const [link, setLink] = useState<{ oid: string; event_id: string; amount: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const d = c.data;
  if (!d) return <p className="text-sm text-muted">Loading…</p>;
  async function setStatus(status: string) {
    await api(`/commitments/${id}`, { method: "PATCH", body: { status } });
    c.reload();
    onChanged();
  }
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-lg font-semibold">{d.label}</p>
          <p className="text-sm text-muted">
            {CADENCE[d.cadence]} · ≈ <Money value={d.monthly_equivalent} /> per month
          </p>
        </div>
        <div className="flex gap-2">
          {d.status === "active" ? (
            <>
              <Button size="sm" variant="secondary" onClick={() => setStatus("paused")}>
                Pause
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setStatus("cancelled")}>
                Cancel
              </Button>
            </>
          ) : (
            <Button size="sm" variant="secondary" onClick={() => setStatus("active")}>
              Resume
            </Button>
          )}
        </div>
      </div>
      <Card title="Expected payments">
        <ul className="divide-y divide-line text-sm">
          {d.occurrences.slice(0, 14).map((o: any) => (
            <li key={o.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span>
                {shortDate(o.due_date)} {o.sequence_no && <span className="text-muted">({o.sequence_no}/{o.sequence_total})</span>}
              </span>
              <span className="flex items-center gap-2">
                <Money value={o.expected_amount} />
                <Badge tone={o.status === "paid" ? "brand" : o.status === "partially_paid" ? "warn" : "neutral"}>{o.status.replace("_", " ")}</Badge>
                {o.status !== "paid" && (
                  <button className="text-xs text-brand" onClick={() => setLink({ oid: o.id, event_id: "", amount: o.outstanding ?? o.expected_amount ?? "" })}>
                    Link payment
                  </button>
                )}
              </span>
            </li>
          ))}
        </ul>
      </Card>
      {link && (
        <Card title="Link a recorded transaction">
          <div className="grid gap-2 sm:grid-cols-[1fr_140px_auto]">
            <Select value={link.event_id} onChange={(e) => setLink({ ...link, event_id: e.target.value })}>
              <option value="">Choose transaction</option>
              {(tx.data ?? []).map((t) => (
                <option key={t.id} value={t.id}>
                  {shortDate(t.date)} · {t.description} · RM{t.amount}
                </option>
              ))}
            </Select>
            <MoneyInput value={link.amount} onChange={(v) => setLink({ ...link, amount: v })} />
            <Button
              size="sm"
              onClick={async () => {
                try {
                  await api(`/commitments/occurrences/${link.oid}/links`, { method: "POST", body: { event_id: link.event_id, amount: link.amount, link_kind: "payment" } });
                  setLink(null);
                  c.reload();
                  onChanged();
                } catch (e) {
                  setErr((e as ApiError).problem.detail);
                }
              }}
            >
              Link
            </Button>
          </div>
          <p className="mt-2 text-xs text-muted">Linking never creates a new transaction — it only connects the plan to what you already recorded.</p>
          {err && <Alert tone="danger">{err}</Alert>}
        </Card>
      )}
    </div>
  );
}

const QUALITY: Record<string, "brand" | "warn" | "neutral"> = { strong: "brand", moderate: "warn", weak: "neutral" };

function Discovered({ accounts, onChanged }: { accounts: any; onChanged: () => void }) {
  const c = useApi<any[]>("/commitments/discovery/candidates");
  const [err, setErr] = useState<string | null>(null);
  const [edit, setEdit] = useState<any | null>(null);
  async function run() {
    await api("/commitments/discovery/run", { method: "POST", body: {} });
    c.reload();
  }
  async function act(id: string, what: string, body: unknown = {}) {
    try {
      setErr(null);
      await api(`/commitments/discovery/candidates/${id}/${what}`, { method: "POST", body });
      setEdit(null);
      c.reload();
      onChanged();
    } catch (e) {
      setErr((e as ApiError).problem.detail);
    }
  }
  const list = c.data ?? [];
  return (
    <section aria-label="Discovered commitments" className="mb-5">
      <div className="mb-2 flex items-center justify-between">
        <h2 className="text-sm font-semibold text-muted">Found in your statements ({list.length})</h2>
        <Button size="sm" variant="secondary" onClick={run}>
          Look again
        </Button>
      </div>
      {err && <Alert tone="danger">{err}</Alert>}
      {list.length === 0 && <p className="text-sm text-muted">Nothing new found. Suggestions appear after you post statements; nothing is added until you confirm it.</p>}
      <div className="grid gap-3 md:grid-cols-2">
        {list.map((x: any) => (
          <Card key={x.id} title={x.label} action={<Badge tone={QUALITY[x.evidence_quality]}>{x.evidence_quality} evidence</Badge>}>
            <p className="text-sm">{x.reason}</p>
            <p className="mt-1 text-xs text-muted">
              {x.type === "new" ? x.kind.replace("_", " ") : x.type.replace("_", " ")}
              {x.cadence ? ` · ${CADENCE[x.cadence]}` : ""} · seen {x.occurrences_seen}× {x.first_seen ? `since ${shortDate(x.first_seen)}` : ""}
              {x.estimated_next ? ` · next about ${shortDate(x.estimated_next)}` : ""}
            </p>
            {x.typical_amount && (
              <p className="text-sm">
                Usually <Money value={x.typical_amount} />
                {x.amount_profile === "variable" ? <> (RM{x.amount_min}–RM{x.amount_max})</> : null}
              </p>
            )}
            {x.missing_info.length > 0 && <p className="mt-1 text-xs text-muted">Not known yet: {x.missing_info.join(", ").replaceAll("_", " ")}</p>}
            {x.possible_existing && <p className="mt-1 text-xs">Looks like your existing: {x.possible_existing.label}</p>}
            <ul className="mt-2 max-h-28 divide-y divide-line overflow-auto text-xs text-muted">
              {x.evidence.map((e: any, i: number) => (
                <li key={i} className="flex justify-between py-1">
                  <span>
                    {shortDate(e.date)} · {e.description}
                    {e.source?.printed ? ` — “${e.source.printed}” (p.${e.source.page ?? "?"})` : ""}
                  </span>
                  <Money value={e.amount} />
                </li>
              ))}
            </ul>
            <p className="mt-1 text-[11px] text-muted">
              Rule {x.rule.code} v{x.rule.version}
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              {x.kind === "spending_habit" ? (
                <Button size="sm" onClick={() => act(x.id, "habit")}>
                  Record as habit
                </Button>
              ) : (
                <Button size="sm" onClick={() => (x.type === "new" ? setEdit({ ...x, form: { kind: x.kind === "unknown" ? "subscription" : x.kind, cadence: x.cadence || "monthly", label: x.label, funding_account_id: x.funding_account_id || "" } }) : act(x.id, "confirm"))}>
                  {x.type === "missed_charge" ? "Mark cancelled" : "Confirm"}
                </Button>
              )}
              {x.type === "new" && x.kind !== "spending_habit" && (
                <Button size="sm" variant="secondary" onClick={() => act(x.id, "habit")}>
                  Just a habit
                </Button>
              )}
              {x.type === "new" && (
                <Button size="sm" variant="secondary" onClick={() => act(x.id, "one-time")}>
                  One-time
                </Button>
              )}
              <Button size="sm" variant="ghost" onClick={() => act(x.id, "dismiss")}>
                {x.type === "missed_charge" || x.type === "price_change" ? "Keep as is" : "Dismiss"}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => act(x.id, "ignore", { scope: "merchant" })}>
                Ignore this merchant
              </Button>
            </div>
          </Card>
        ))}
      </div>
      <Modal open={!!edit} onClose={() => setEdit(null)} title="Confirm commitment">
        {edit && (
          <div className="space-y-3">
            <p className="text-sm text-muted">This only creates a plan. Nothing is posted to your books.</p>
            <Field label="Name">
              <Input value={edit.form.label} onChange={(e) => setEdit({ ...edit, form: { ...edit.form, label: e.target.value } })} />
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Type">
                <Select value={edit.form.kind} onChange={(e) => setEdit({ ...edit, form: { ...edit.form, kind: e.target.value } })}>
                  {KINDS.map(([v, l]) => (
                    <option key={v} value={v}>
                      {l}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="How often">
                <Select value={edit.form.cadence} onChange={(e) => setEdit({ ...edit, form: { ...edit.form, cadence: e.target.value } })}>
                  {Object.entries(CADENCE).map(([v, l]) => (
                    <option key={v} value={v}>
                      {l}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>
            <Field label="Paid with">
              <AccountSelect accounts={accounts} kinds={["bank", "ewallet", "cash", "credit_card"]} value={edit.form.funding_account_id} onChange={(v) => setEdit({ ...edit, form: { ...edit.form, funding_account_id: v } })} />
            </Field>
            <Button className="w-full" onClick={() => act(edit.id, "confirm", { ...edit.form, funding_account_id: edit.form.funding_account_id || undefined })}>
              Create commitment
            </Button>
          </div>
        )}
      </Modal>
    </section>
  );
}
