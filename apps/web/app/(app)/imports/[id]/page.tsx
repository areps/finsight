"use client";

import clsx from "clsx";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { AccountSelect, CategorySelect, useAccounts } from "@/components/pickers";
import { Alert, Badge, Button, Card, Field, Input, Modal, Money, PageHeader, Row, Select } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";
import { shortDate } from "@/lib/format";

type Line = {
  id: string;
  line_no: number;
  page: number | null;
  bbox: number[] | null;
  raw_text: string | null;
  txn_date: string;
  description: string;
  amount: string;
  direction: "debit" | "credit";
  running_balance: string | null;
  line_type: string;
  tier: string;
  state: string;
  edited: boolean;
  extracted: any;
  proposal: any;
  decision: any;
  removed_reason: string | null;
  event_id: string | null;
  link: { posting_id: string; kind: string } | null;
  card: string | null;
  owner_check: { result: "ok" | "wrong"; fields: string[]; note: string | null } | null;
  changed_fields: string[];
};

const RECON: Record<string, { label: string; tone: "brand" | "warn" | "danger" }> = {
  reconciled: { label: "Reconciled", tone: "brand" },
  unanchored_confirmed: { label: "Unanchored — confirmed by you", tone: "warn" },
  exception_approved: { label: "Exception approved — not reconciled", tone: "warn" },
  unresolved: { label: "Not reconciled", tone: "danger" },
};
const READY: Record<string, string> = {
  ready: "Every applicable check passed",
  unanchored: "No balances printed to check against",
  failed: "Some checks failed",
};
const CHECK_TONE: Record<string, "brand" | "danger" | "warn" | "neutral"> = { pass: "brand", fail: "danger", warn: "warn", "n/a": "neutral" };

const ACTION_LABEL: Record<string, string> = {
  attach: "Same as an entry already in Finsight",
  spend: "Spending",
  refund: "Refund",
  charge: "Bank / card charge",
  charge_reversal: "Charge refunded by the bank",
  income_other: "Other income (interest, rental…)",
  unknown_money: "Money from an unknown source (kept unresolved)",
  transfer: "Transfer between my accounts",
  ewallet_reload: "eWallet reload",
  card_repayment: "Credit card payment",
  loan_repayment: "Loan / financing payment",
  bnpl_instalment: "BNPL instalment paid from this account (not new spending)",
  reimbursement: "Someone paying me back",
  salary: "Salary",
  replace: "Replaces my manual entry (amount was wrong)",
};
const DEBIT_ACTIONS = ["attach", "spend", "charge", "transfer", "ewallet_reload", "card_repayment", "loan_repayment", "bnpl_instalment", "replace"];
const CREDIT_ACTIONS = ["attach", "refund", "charge_reversal", "income_other", "unknown_money", "transfer", "ewallet_reload", "card_repayment", "reimbursement", "salary", "replace"];
const CHARGE_CODES = [
  ["5990", "Bank charges"],
  ["5920", "Card fees"],
  ["5910", "Card finance charges / interest"],
  ["5930", "Late charges"],
  ["5960", "FX fees"],
  ["5940", "Loan interest / profit"],
  ["5950", "BNPL fees"],
];
const INCOME_CODES = [
  ["4310", "Interest / hibah / profit"],
  ["4320", "Dividends / distributions"],
  ["4210", "Freelance / side income"],
  ["4220", "Rental income"],
  ["4290", "Other income"],
];

export default function ReviewPage() {
  const { id } = useParams<{ id: string }>();
  const st = useApi<any>(`/statements/${id}`);
  const doc = useApi<any>(st.data?.document_id ? `/documents/${st.data.document_id}` : null);
  const [sel, setSel] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const lines: Line[] = st.data?.lines ?? [];
  const current = lines.find((l) => l.id === sel) ?? null;
  const [page, setPage] = useState(1);
  useEffect(() => {
    if (current?.page) setPage(current.page);
  }, [current?.page]);

  if (st.error) return <Alert tone="danger">{st.error.problem.detail}</Alert>;
  if (!st.data) return <p className="text-sm text-muted">Loading…</p>;
  const s = st.data;
  const recon = RECON[s.reconciliation_status];
  const staged = s.status === "staged";
  const run = async (fn: () => Promise<any>) => {
    setErr(null);
    try {
      const out = await fn();
      if (out && out.lines) st.setData(out);
      else await st.reload();
    } catch (x) {
      const p = (x as ApiError).problem;
      setErr(p.detail + ((p as any).lines ? ` Rows: ${(p as any).lines.join(", ")}.` : ""));
    }
  };

  return (
    <>
      <PageHeader
        title="Review statement"
        subtitle={
          <>
            {doc.data?.name} · {s.period_start ? `${shortDate(s.period_start)} – ${shortDate(s.period_end)}` : "period not printed"} · read by{" "}
            {({ T0: "CSV", T1: "PDF text", T2: "local OCR", T3: "Claude", T4: "manual entry" } as any)[s.tier]}
          </>
        }
        action={
          <Link href="/imports" className="text-sm font-semibold text-brand">
            ← All documents
          </Link>
        }
      />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Badge tone={recon.tone}>{recon.label}</Badge>
        <Badge tone={s.status === "posted" ? "neutral" : "info"}>{s.status === "posted" ? "Posted" : s.status === "rejected" ? "Rejected" : "Not posted yet"}</Badge>
        {s.counts.duplicates > 0 && <Badge tone="info">{s.counts.duplicates} already imported</Badge>}
        {s.probable_redownload_of && <Badge tone="warn">Probably a re-download of an earlier statement</Badge>}
        <span className="text-xs text-muted">{READY[s.readiness]}</span>
      </div>
      {err && (
        <div className="mb-4">
          <Alert tone="danger">{err}</Alert>
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
        <div className="space-y-4">
          <Header s={s} staged={staged} run={run} />
          <Checks s={s} />
          {doc.data && <PageView doc={doc.data} page={page} setPage={setPage} line={current} />}
          <OwnerCheck s={s} page={page} run={run} />
          {s.cards?.length > 0 && <CardsPanel s={s} />}
        </div>
        <div className="space-y-4">
          <Card title={`Rows (${s.counts.rows})`} action={s.counts.need_decision > 0 ? <Badge tone="warn">{s.counts.need_decision} need your decision</Badge> : undefined}>
            <ul className="-mx-4 divide-y divide-line sm:-mx-5">
              {lines.map((l) => (
                <LineRow key={l.id} l={l} selected={l.id === sel} onClick={() => setSel(l.id === sel ? null : l.id)} />
              ))}
            </ul>
            {staged && <AddLine id={s.id} run={run} />}
          </Card>
          {current && <LinePanel key={current.id} l={current} s={s} run={run} />}
          {staged && <PostPanel s={s} run={run} />}
        </div>
      </div>
    </>
  );
}

function Header({ s, staged, run }: { s: any; staged: boolean; run: (fn: () => Promise<any>) => void }) {
  const accounts = useAccounts();
  const acc = accounts.data?.find((a) => a.id === s.account_id);
  return (
    <Card title="Statement">
      {staged && (
        <Field label="Account">
          <AccountSelect
            accounts={accounts.data}
            kinds={["bank", "credit_card", "ewallet", "cash"]}
            value={s.account_id ?? ""}
            onChange={(v) => run(() => api(`/statements/${s.id}`, { method: "PATCH", body: { financial_account_id: v || null } }))}
          />
        </Field>
      )}
      {!staged && <Row label="Account" value={acc?.nickname ?? "—"} />}
      <Row label="Account number (last 4)" value={s.account_masked ?? "not printed"} />
      <Row label="Opening balance" value={<Money value={s.opening_balance} />} />
      <Row label="Closing balance" value={<Money value={s.closing_balance} />} />
      {s.printed?.minimum_payment && <Row label="Minimum payment" value={<Money value={s.printed.minimum_payment} />} />}
      {s.due_date && <Row label="Payment due" value={shortDate(s.due_date)} />}
      {s.difference && s.difference !== "0.00" && <Row label="Unexplained difference" value={<Money value={s.difference} />} strong />}
      {s.exception && (
        <div className="mt-2">
          <Alert tone="warn">
            Posted as an exception on {shortDate(s.exception.approved_at?.slice(0, 10))}: “{s.exception.reason}”. The difference stays visible; nothing was adjusted.
          </Alert>
        </div>
      )}
      {s.ledger_check && s.ledger_check.status !== "n/a" && (
        <div className="mt-2">
          <Alert tone={s.ledger_check.status === "agrees" ? "brand" : "warn"}>
            {s.ledger_check.detail} Finsight <Money value={s.ledger_check.finsight_balance} /> · statement <Money value={s.ledger_check.statement_closing} />
            {s.ledger_check.card_cycle && ` · card statement figures: ${s.ledger_check.card_cycle}`}
          </Alert>
        </div>
      )}
    </Card>
  );
}

function Checks({ s }: { s: any }) {
  return (
    <Card title="Checks">
      <ul className="space-y-1.5 text-sm">
        {s.validation.map((c: any) => (
          <li key={c.check} className="flex items-start gap-2">
            <Badge tone={CHECK_TONE[c.status]}>{c.status === "n/a" ? "n/a" : c.status}</Badge>
            <span className={clsx(c.status === "n/a" && "text-muted")}>{c.detail}</span>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-xs text-muted">Passing these checks doesn&apos;t prove every row was read correctly — please glance through the rows before posting.</p>
    </Card>
  );
}

function PageView({ doc, page, setPage, line }: { doc: any; page: number; setPage: (n: number) => void; line: Line | null }) {
  const [natural, setNatural] = useState<{ w: number; shown: number } | null>(null);
  const [locked, setLocked] = useState(false);
  const [pw, setPw] = useState("");
  if (doc.mime === "text/csv") return null;
  if (!doc.working_copy && doc.mime === "application/pdf")
    return (
      <Card title="Document">
        <p className="mb-2 text-sm text-muted">The temporary decrypted copy was removed. Enter the password to view the pages again.</p>
        <div className="flex gap-2">
          <Input type="password" value={pw} onChange={(e) => setPw(e.target.value)} />
          <Button onClick={() => api(`/documents/${doc.id}/unlock`, { method: "POST", body: { password: pw || "-" } }).then(() => window.location.reload())}>Unlock</Button>
        </div>
      </Card>
    );
  const k = natural ? (doc.bbox_scale * natural.shown) / natural.w : 0;
  const box = line?.bbox && line.page === page && natural ? line.bbox : null;
  return (
    <Card
      title="Document"
      action={
        (doc.pages ?? 1) > 1 ? (
          <div className="flex items-center gap-2 text-sm">
            <Button size="sm" variant="ghost" disabled={page <= 1} onClick={() => setPage(page - 1)}>
              ‹
            </Button>
            {page} / {doc.pages}
            <Button size="sm" variant="ghost" disabled={page >= doc.pages} onClick={() => setPage(page + 1)}>
              ›
            </Button>
          </div>
        ) : undefined
      }
    >
      {locked ? (
        <p className="text-sm text-muted">Page unavailable.</p>
      ) : (
        <div className="relative overflow-hidden rounded-lg border border-line">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={`/api/v1/documents/${doc.id}/pages/${page}`}
            alt={`Page ${page}`}
            className="block w-full"
            onLoad={(e) => setNatural({ w: e.currentTarget.naturalWidth, shown: e.currentTarget.clientWidth })}
            onError={() => setLocked(true)}
          />
          {box && (
            <div
              aria-hidden
              className="pointer-events-none absolute rounded-sm border-2 border-brand bg-brand/10"
              style={{ left: box[0] * k - 3, top: box[1] * k - 3, width: (box[2] - box[0]) * k + 6, height: (box[3] - box[1]) * k + 6 }}
            />
          )}
        </div>
      )}
    </Card>
  );
}

function LineRow({ l, selected, onClick }: { l: Line; selected: boolean; onClick: () => void }) {
  const t = l.decision ?? l.proposal ?? {};
  const needs = l.state !== "posted" && l.state !== "removed" && !l.decision && (l.proposal?.needs_decision || !l.proposal?.action);
  return (
    <li>
      <button onClick={onClick} className={clsx("flex w-full items-start gap-3 px-4 py-2.5 text-left sm:px-5", selected ? "bg-brand-soft" : "hover:bg-surface-2")}>
        <div className="w-14 shrink-0 pt-0.5 text-xs text-muted">{shortDate(l.txn_date).replace(/ \d{4}$/, "")}</div>
        <div className="min-w-0 flex-1">
          <p className={clsx("truncate text-sm", l.state === "removed" && "line-through text-muted")}>{l.description}</p>
          <div className="mt-0.5 flex flex-wrap gap-1">
            {l.state === "duplicate" && <Badge tone="info">Already imported</Badge>}
            {l.state === "posted" && <Badge>{l.link?.kind === "created" ? "Posted" : l.link?.kind === "duplicate" ? "Duplicate evidence" : "Matched"}</Badge>}
            {needs && <Badge tone="warn">Needs decision</Badge>}
            {!needs && l.state !== "posted" && l.state !== "removed" && t.action && <Badge tone="neutral">{ACTION_LABEL[t.action]}</Badge>}
            {l.edited && <Badge tone="info">Edited</Badge>}
            {l.card && <Badge tone="neutral">{l.card}</Badge>}
            {l.owner_check?.result === "ok" && <Badge tone="brand">Checked</Badge>}
            {l.owner_check?.result === "wrong" && <Badge tone="danger">Read wrongly</Badge>}
            {l.tier === "T3" && <Badge tone="warn">Claude</Badge>}
          </div>
        </div>
        <Money value={l.direction === "debit" ? `-${l.amount}` : l.amount} className="text-sm font-semibold" />
      </button>
    </li>
  );
}

function LinePanel({ l, s, run }: { l: Line; s: any; run: (fn: () => Promise<any>) => void }) {
  const staged = s.status === "staged" && (l.state === "staged" || l.state === "duplicate");
  const posted = l.state === "posted";
  const initial = l.decision ?? (l.proposal?.action ? l.proposal : { action: "", params: {} });
  const [action, setAction] = useState<string>(initial.action ?? "");
  const [params, setParams] = useState<any>(initial.params ?? {});
  const [reason, setReason] = useState("");
  const [edit, setEdit] = useState(false);
  const [correct, setCorrect] = useState(false);
  const actions = l.direction === "debit" ? DEBIT_ACTIONS : CREDIT_ACTIONS;

  return (
    <Card title={`Row ${l.line_no}`}>
      <Row label="Date" value={shortDate(l.txn_date)} />
      <Row label="Description" value={l.description} />
      <Row label={l.direction === "debit" ? "Money out" : "Money in"} value={<Money value={l.amount} />} />
      {l.running_balance && <Row label="Balance printed" value={<Money value={l.running_balance} />} />}
      {(l as any).original_currency && (
        <Row
          label="Foreign amount"
          value={`${(l as any).original_currency} ${(l as any).original_amount} · rate ${(l as any).fx_rate_derived} (derived from the statement)`}
        />
      )}
      {l.card && <Row label="Card" value={l.card} />}
      {l.raw_text && <p className="mt-1 rounded bg-surface-2 px-2 py-1 font-mono text-xs text-muted">{l.raw_text}</p>}
      {l.state !== "removed" && (
        <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-line px-3 py-2">
          <span className="text-sm">Does this row match the document?</span>
          <Button size="sm" variant={l.owner_check?.result === "ok" ? "primary" : "secondary"} onClick={() => run(() => api(`/statement-lines/${l.id}/check`, { method: "PUT", body: { result: "ok" } }))}>
            Yes, matches
          </Button>
          {staged ? (
            <Button size="sm" variant="ghost" onClick={() => setEdit(true)}>
              No — fix it
            </Button>
          ) : (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                const note = prompt("What was read wrongly? (e.g. the date, the description)");
                if (note) run(() => api(`/statement-lines/${l.id}/check`, { method: "PUT", body: { result: "wrong", note } }));
              }}
            >
              No — it was read wrongly
            </Button>
          )}
        </div>
      )}
      {l.edited && l.extracted && (
        <p className="mt-1 text-xs text-muted">
          As read: {l.extracted.txn_date} · {l.extracted.description} · {l.extracted.amount} {l.extracted.direction}
        </p>
      )}
      {l.proposal?.why && !posted && (
        <div className="mt-3">
          <Alert tone={l.proposal.needs_decision ? "warn" : "info"}>{l.proposal.why}</Alert>
        </div>
      )}
      {staged && (
        <div className="mt-3 space-y-3">
          <Field label="What is this row?">
            <Select
              value={action}
              onChange={(e) => {
                setAction(e.target.value);
                setParams(e.target.value === "attach" && l.proposal?.params?.posting_id ? l.proposal.params : {});
              }}
            >
              <option value="">Choose…</option>
              {actions.map((a) => (
                <option key={a} value={a}>
                  {ACTION_LABEL[a]}
                </option>
              ))}
            </Select>
          </Field>
          <Params action={action} params={params} setParams={setParams} l={l} s={s} />
          {l.state === "duplicate" && !(action === "attach" && params.link_kind === "duplicate") && (
            <Field label="Why is this a separate transaction?" hint="Required: this row looks already imported.">
              <Input value={reason} onChange={(e) => setReason(e.target.value)} />
            </Field>
          )}
          <div className="flex flex-wrap gap-2">
            <Button
              disabled={!action}
              onClick={() =>
                run(() =>
                  api(`/statement-lines/${l.id}/decision`, { method: "PUT", body: { action, params, override_reason: reason || null } }),
                )
              }
            >
              {l.proposal?.action === action && l.proposal?.needs_decision ? "Confirm" : "Save decision"}
            </Button>
            <Button variant="secondary" onClick={() => setEdit(true)}>
              Fix what was read
            </Button>
            <Button
              variant="ghost"
              onClick={() => {
                const r = prompt("Why should this row not be imported?");
                if (r) run(() => api(`/statement-lines/${l.id}/remove`, { method: "POST", body: { reason: r } }));
              }}
            >
              Remove row
            </Button>
          </div>
        </div>
      )}
      {posted && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {l.event_id && (
            <Link href={`/transactions?open=${l.event_id}`} className="text-sm font-semibold text-brand">
              Open transaction
            </Link>
          )}
          <Button size="sm" variant="secondary" onClick={() => setCorrect(true)}>
            This is wrong — correct it
          </Button>
        </div>
      )}
      <EditModal open={edit} onClose={() => setEdit(false)} l={l} cards={(s.cards ?? []).map((c: any) => c.card)} run={run} />
      <CorrectModal open={correct} onClose={() => setCorrect(false)} l={l} s={s} run={run} />
    </Card>
  );
}

function Params({ action, params, setParams, l, s }: { action: string; params: any; setParams: (p: any) => void; l: Line; s: any }) {
  const accounts = useAccounts();
  const people = useApi<{ people: { counterparty_id: string; name: string; outstanding: string }[] }>(action === "reimbursement" ? "/reimbursements" : null);
  const sources = useApi<any[]>(action === "salary" ? "/income-sources" : null);
  const records = useApi<any[]>(action === "salary" ? "/income-records" : null);
  const others = useMemo(() => (accounts.data ?? []).filter((a) => a.id !== s.account_id), [accounts.data, s.account_id]);
  const set = (k: string, v: any) => setParams({ ...params, [k]: v });
  switch (action) {
    case "attach":
      return (
        <Field label="Which existing entry?" hint="Only entries on this account with the same amount and a close date are listed.">
          <Select value={params.posting_id ?? ""} onChange={(e) => setParams({ posting_id: e.target.value, link_kind: "matched" })}>
            <option value="">Choose…</option>
            {l.state === "duplicate" && l.proposal?.params?.posting_id && <option value={l.proposal.params.posting_id}>Already imported earlier (keep as evidence)</option>}
            {(l.proposal?.candidates ?? []).map((c: any) => (
              <option key={c.posting_id} value={c.posting_id}>
                {shortDate(c.date)} · {c.description} · {c.evidence === "statement_reconciled" ? "from a statement" : "entered by you"}
              </option>
            ))}
          </Select>
        </Field>
      );
    case "spend":
    case "refund":
      return (
        <Field label="Category">
          <CategorySelect value={params.category_code ?? ""} onChange={(v) => set("category_code", v)} />
        </Field>
      );
    case "charge":
    case "charge_reversal":
      return (
        <Field label="Type of charge">
          <Select value={params.account_code ?? ""} onChange={(e) => set("account_code", e.target.value)}>
            <option value="">Choose…</option>
            {CHARGE_CODES.map(([c, n]) => (
              <option key={c} value={c}>
                {n}
              </option>
            ))}
          </Select>
        </Field>
      );
    case "income_other":
      return (
        <Field label="Type of income">
          <Select value={params.income_code ?? ""} onChange={(e) => set("income_code", e.target.value)}>
            <option value="">Choose…</option>
            {INCOME_CODES.map(([c, n]) => (
              <option key={c} value={c}>
                {n}
              </option>
            ))}
          </Select>
        </Field>
      );
    case "unknown_money":
      return (
        <Field label="From (if you know the name)" hint="Kept as unresolved money — not income, not spendable — until you classify it.">
          <Input value={params.from_name ?? ""} onChange={(e) => set("from_name", e.target.value)} />
        </Field>
      );
    case "transfer":
    case "ewallet_reload":
    case "card_repayment":
      return (
        <Field label={l.direction === "debit" ? "Money went to" : "Money came from"}>
          <AccountSelect
            accounts={others}
            kinds={action === "ewallet_reload" ? (l.direction === "debit" ? ["ewallet"] : ["bank", "credit_card"]) : action === "card_repayment" ? (s.statement_type === "card" ? ["bank", "ewallet", "cash"] : ["credit_card"]) : undefined}
            value={params.other_account_id ?? ""}
            onChange={(v) => set("other_account_id", v)}
          />
        </Field>
      );
    case "loan_repayment":
      return (
        <Field label="Loan" hint="The principal / interest split can be added later from the loan page; until then it waits in 'awaiting allocation'.">
          <AccountSelect accounts={accounts.data} kinds={["loan"]} value={params.loan_account_id ?? ""} onChange={(v) => setParams({ loan_account_id: v })} />
        </Field>
      );
    case "reimbursement":
      return (
        <Field label="Who paid you back?">
          <Select value={params.counterparty_id ?? ""} onChange={(e) => setParams({ counterparty_id: e.target.value })}>
            <option value="">Choose…</option>
            {(people.data?.people ?? []).map((p) => (
              <option key={p.counterparty_id} value={p.counterparty_id}>
                {p.name} (owes {p.outstanding})
              </option>
            ))}
          </Select>
        </Field>
      );
    case "salary": {
      const open = (records.data ?? []).filter((r) => r.deposit_amount === null);
      return (
        <div className="space-y-3">
          <Field label="Pay record" hint="Link to a payslip you entered, or start a new pay period. The pay period is never guessed.">
            <Select value={params.record_id ?? ""} onChange={(e) => setParams(e.target.value ? { record_id: e.target.value } : {})}>
              <option value="">New pay period…</option>
              {open.map((r: any) => (
                <option key={r.id} value={r.id}>
                  {r.pay_period_start} – {r.pay_period_end} · net {r.net_amount}
                </option>
              ))}
            </Select>
          </Field>
          {!params.record_id && (
            <div className="grid gap-3 sm:grid-cols-3">
              <Field label="Income source">
                <Select value={params.income_source_id ?? ""} onChange={(e) => set("income_source_id", e.target.value)}>
                  <option value="">Choose…</option>
                  {(sources.data ?? []).map((x: any) => (
                    <option key={x.id} value={x.id}>
                      {x.name}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Pay period from">
                <Input type="date" value={params.period_start ?? ""} onChange={(e) => set("period_start", e.target.value)} />
              </Field>
              <Field label="to">
                <Input type="date" value={params.period_end ?? ""} onChange={(e) => set("period_end", e.target.value)} />
              </Field>
            </div>
          )}
        </div>
      );
    }
    case "replace":
      return <ReplaceParams params={params} setParams={setParams} l={l} s={s} />;
    default:
      return null;
  }
}

function ReplaceParams({ params, setParams, l, s }: { params: any; setParams: (p: any) => void; l: Line; s: any }) {
  const tx = useApi<any[]>(s.account_id ? `/transactions?account_id=${s.account_id}&start=${shiftDate(l.txn_date, -7)}&end=${shiftDate(l.txn_date, 7)}` : null);
  return (
    <div className="space-y-3">
      <Field label="Your manual entry to replace">
        <Select
          value={params.event_id ?? ""}
          onChange={async (e) => {
            const ev = e.target.value ? await api(`/transactions/${e.target.value}`) : null;
            const leg = ev?.journals?.[0]?.lines?.find((x: any) => x.line_role === "cash_movement");
            setParams({ ...params, event_id: e.target.value, posting_id: leg?.posting_id, then: params.then ?? { action: "spend", params: {} } });
          }}
        >
          <option value="">Choose…</option>
          {(tx.data ?? [])
            .filter((t) => !t.reversed)
            .map((t) => (
              <option key={t.id} value={t.id}>
                {shortDate(t.date)} · {t.description} · {t.amount}
              </option>
            ))}
        </Select>
      </Field>
      <Field label="The corrected entry is">
        <CategorySelect value={params.then?.params?.category_code ?? ""} onChange={(v) => setParams({ ...params, then: { action: l.direction === "debit" ? "spend" : "refund", params: { category_code: v } } })} />
      </Field>
    </div>
  );
}

function shiftDate(iso: string, days: number) {
  const d = new Date(iso + "T00:00:00");
  d.setDate(d.getDate() + days);
  return d.toISOString().slice(0, 10);
}

function EditModal({ open, onClose, l, cards, run }: { open: boolean; onClose: () => void; l: Line; cards: string[]; run: (fn: () => Promise<any>) => void }) {
  const [f, setF] = useState({ txn_date: l.txn_date, description: l.description, amount: l.amount, direction: l.direction, running_balance: l.running_balance ?? "", card: l.card ?? "" });
  return (
    <Modal open={open} onClose={onClose} title="Fix what was read">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Date">
          <Input type="date" value={f.txn_date} onChange={(e) => setF({ ...f, txn_date: e.target.value })} />
        </Field>
        <Field label="Direction">
          <Select value={f.direction} onChange={(e) => setF({ ...f, direction: e.target.value as any })}>
            <option value="debit">Money out</option>
            <option value="credit">Money in</option>
          </Select>
        </Field>
        <div className="sm:col-span-2">
          <Field label="Description">
            <Input value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />
          </Field>
        </div>
        <Field label="Amount">
          <Input inputMode="decimal" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} />
        </Field>
        <Field label="Balance printed">
          <Input inputMode="decimal" value={f.running_balance} onChange={(e) => setF({ ...f, running_balance: e.target.value })} />
        </Field>
        {cards.length > 1 && (
          <div className="sm:col-span-2">
            <Field label="Card">
              <Select value={f.card} onChange={(e) => setF({ ...f, card: e.target.value })}>
                {cards.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
        )}
        <p className="text-xs text-muted sm:col-span-2">The value as originally read is kept, and the change is recorded.</p>
        <div className="flex justify-end sm:col-span-2">
          <Button
            onClick={() => {
              const body: any = { ...f, running_balance: f.running_balance || null, card: f.card || null };
              if (!l.card && !f.card) delete body.card;
              run(() => api(`/statement-lines/${l.id}`, { method: "PATCH", body }));
              onClose();
            }}
          >
            Save
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function CorrectModal({ open, onClose, l, s, run }: { open: boolean; onClose: () => void; l: Line; s: any; run: (fn: () => Promise<any>) => void }) {
  const [action, setAction] = useState("");
  const [params, setParams] = useState<any>({});
  const [reason, setReason] = useState("");
  const actions = (l.direction === "debit" ? DEBIT_ACTIONS : CREDIT_ACTIONS).filter((a) => a !== "replace");
  return (
    <Modal open={open} onClose={onClose} title="Correct a posted row" wide>
      <div className="space-y-3">
        <Alert tone="info">
          {l.link?.kind === "created"
            ? "The entry this row created will be reversed and the corrected entry posted, together, as one audited correction. The bank line stays exactly as the statement shows."
            : "This row will be unmatched from the entry it was attached to, then recorded as you choose."}
        </Alert>
        <Field label="What is this row really?">
          <Select value={action} onChange={(e) => (setAction(e.target.value), setParams({}))}>
            <option value="">Choose…</option>
            {actions.map((a) => (
              <option key={a} value={a}>
                {ACTION_LABEL[a]}
              </option>
            ))}
          </Select>
        </Field>
        <Params action={action} params={params} setParams={setParams} l={l} s={s} />
        <Field label="What was wrong?">
          <Input value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <div className="flex justify-end">
          <Button
            disabled={!action || reason.trim().length < 5}
            onClick={() => {
              run(() => api(`/statement-lines/${l.id}/correct`, { method: "POST", body: { action, params, reason } }));
              onClose();
            }}
          >
            Apply correction
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function AddLine({ id, run }: { id: string; run: (fn: () => Promise<any>) => void }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ txn_date: "", description: "", amount: "", direction: "debit", running_balance: "" });
  return (
    <div className="mt-3">
      <Button size="sm" variant="ghost" onClick={() => setOpen(true)}>
        + Add a row that wasn&apos;t read
      </Button>
      <Modal open={open} onClose={() => setOpen(false)} title="Add a row">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Date">
            <Input type="date" value={f.txn_date} onChange={(e) => setF({ ...f, txn_date: e.target.value })} />
          </Field>
          <Field label="Direction">
            <Select value={f.direction} onChange={(e) => setF({ ...f, direction: e.target.value })}>
              <option value="debit">Money out</option>
              <option value="credit">Money in</option>
            </Select>
          </Field>
          <div className="sm:col-span-2">
            <Field label="Description">
              <Input value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />
            </Field>
          </div>
          <Field label="Amount">
            <Input inputMode="decimal" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} />
          </Field>
          <Field label="Balance printed (optional)">
            <Input inputMode="decimal" value={f.running_balance} onChange={(e) => setF({ ...f, running_balance: e.target.value })} />
          </Field>
          <div className="flex justify-end sm:col-span-2">
            <Button
              disabled={!f.txn_date || !f.description || !f.amount}
              onClick={() => {
                run(() => api(`/statements/${id}/lines`, { method: "POST", body: { ...f, running_balance: f.running_balance || null } }));
                setOpen(false);
              }}
            >
              Add row
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

function PostPanel({ s, run }: { s: any; run: (fn: () => Promise<any>) => void }) {
  const [confirm, setConfirm] = useState(false);
  const [reason, setReason] = useState("");
  const blocked = s.counts.need_decision > 0;
  return (
    <Card title="Post to your ledger">
      {blocked && <Alert tone="warn">{s.counts.need_decision} row(s) still need your decision.</Alert>}
      {s.readiness === "unanchored" && (
        <label className="mt-2 flex items-start gap-2 text-sm">
          <input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} className="mt-1" />
          This file has no balances to check against. I&apos;ve checked the rows and they are right.
        </label>
      )}
      {s.readiness === "failed" && (
        <div className="mt-2 space-y-2">
          <Alert tone="danger">This statement doesn&apos;t reconcile. Fix the rows above, or post it as an exception: it will stay marked “not reconciled” with the difference shown.</Alert>
          <Field label="Reason for posting as an exception">
            <Input value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
        </div>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        <Button
          disabled={blocked || (s.readiness === "unanchored" && !confirm) || (s.readiness === "failed" && reason.trim().length < 5)}
          onClick={() =>
            run(() =>
              api(`/statements/${s.id}/post`, {
                method: "POST",
                idempotent: true,
                body: { confirm_unanchored: confirm, exception_reason: s.readiness === "failed" ? reason : null },
              }),
            )
          }
        >
          {s.readiness === "failed" ? "Post as exception" : "Post statement"}
        </Button>
        <Button
          variant="ghost"
          onClick={() => {
            const r = prompt("Why reject this statement?");
            if (r) run(() => api(`/statements/${s.id}/reject`, { method: "POST", body: { reason: r } }));
          }}
        >
          Reject
        </Button>
      </div>
    </Card>
  );
}

const HEADER_LABEL: Record<string, string> = {
  period_start: "Period start",
  period_end: "Period end",
  opening_balance: "Opening balance",
  closing_balance: "Closing balance",
  issue_date: "Statement date",
  due_date: "Due date",
};

function OwnerCheck({ s, page, run }: { s: any; page: number; run: (fn: () => Promise<any>) => void }) {
  const v = s.owner_validation;
  const [wrong, setWrong] = useState<string[]>([]);
  const onPage = s.lines.filter((l: Line) => l.page === page && l.state !== "removed" && !l.owner_check).length;
  const a = v.accuracy;
  return (
    <Card title="Your check against the document" action={v.verified_at ? <Badge tone="brand">Verified by you</Badge> : <Badge tone="neutral">{v.rows_checked} / {v.rows} rows checked</Badge>}>
      <p className="text-sm text-muted">
        Look at each page beside its rows. Fix anything read wrongly, then confirm the rest. When every row and the header are checked, mark the statement verified — this, not the parser, is what extraction accuracy is measured against.
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" variant="secondary" disabled={onPage === 0} onClick={() => run(() => api(`/statements/${s.id}/check-rows`, { method: "POST", body: { page } }))}>
          {onPage === 0 ? `Page ${page}: all rows checked` : `All ${onPage} unchecked rows on page ${page} match`}
        </Button>
      </div>
      <div className="mt-3 rounded-lg border border-line px-3 py-2">
        <p className="text-sm font-medium">Header (dates and balances)</p>
        {v.header_checked ? (
          <p className="mt-1 text-sm text-muted">
            {s.owner_header_check?.result === "wrong" ? "Marked as read wrongly." : "Checked."}{" "}
            <button className="font-semibold text-brand" onClick={() => run(() => api(`/statements/${s.id}/header-check`, { method: "PUT", body: { result: null } }))}>
              Undo
            </button>
          </p>
        ) : (
          <>
            <div className="mt-2 flex flex-wrap gap-2">
              {Object.entries(HEADER_LABEL).map(([k, label]) => (
                <label key={k} className="flex items-center gap-1 text-xs">
                  <input type="checkbox" checked={wrong.includes(k)} onChange={(e) => setWrong(e.target.checked ? [...wrong, k] : wrong.filter((x) => x !== k))} />
                  {label} wrong
                </label>
              ))}
            </div>
            <div className="mt-2">
              <Button
                size="sm"
                variant="secondary"
                onClick={() => run(() => api(`/statements/${s.id}/header-check`, { method: "PUT", body: wrong.length ? { result: "wrong", fields: wrong } : { result: "ok" } }))}
              >
                {wrong.length ? "Record what was wrong" : "Header matches the document"}
              </Button>
            </div>
          </>
        )}
      </div>
      {!v.verified_at && (
        <div className="mt-3">
          <Button disabled={v.rows_checked < v.rows || !v.header_checked} onClick={() => run(() => api(`/statements/${s.id}/owner-verify`, { method: "POST" }))}>
            Mark statement as verified by me
          </Button>
          {v.unchecked_pages.length > 0 && <p className="mt-1 text-xs text-muted">Pages still to check: {v.unchecked_pages.join(", ")}</p>}
        </div>
      )}
      {a && (
        <div className="mt-3 text-sm">
          <Row label="Rows read correctly" value={`${a.rows_correct} of ${a.rows_truth} (${a.row_accuracy ?? "—"}%)`} />
          <Row label="Fields read correctly" value={`${a.field_accuracy ?? "—"}%`} />
          {(a.rows_missed > 0 || a.rows_spurious > 0) && <Row label="Rows missed / extra" value={`${a.rows_missed} / ${a.rows_spurious}`} />}
          {a.header_fields_wrong.length > 0 && <Row label="Header read wrongly" value={a.header_fields_wrong.map((f: string) => HEADER_LABEL[f] ?? f).join(", ")} />}
        </div>
      )}
    </Card>
  );
}

function CardsPanel({ s }: { s: any }) {
  return (
    <Card title="Cards on this statement">
      <p className="mb-2 text-sm text-muted">One combined card balance in your ledger; each row keeps the card it was charged to.</p>
      {s.cards.map((c: any) => (
        <Row
          key={c.card}
          label={c.card}
          value={
            <>
              {c.rows} rows · out <Money value={c.debits} /> · in <Money value={c.credits} />
            </>
          }
        />
      ))}
    </Card>
  );
}
