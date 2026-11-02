"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useAccounts } from "@/components/pickers";
import { Alert, Badge, Button, Card, Field, Input, Money, PageHeader, Row } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";

type Proposal = {
  id: string;
  ref: string;
  kind: string;
  status: "draft" | "invalid" | "confirmed" | "discarded";
  payload: Record<string, any>;
  why: string | null;
  error: { code: string; detail: string } | null;
  created_id: string | null;
  preview?: {
    ready: boolean;
    missing?: string[];
    blocked_by?: string[];
    problem?: { code: string; detail: string };
    effects?: {
      gross_amount: string | null;
      personal_expense: string;
      accounts: { account: string; change: string }[];
      liabilities: { account: string; owed_change: string }[];
      receivables: { name: string; change: string }[];
      other: { name: string; change: string }[];
    };
  };
  confirm_all?: boolean;
};
type Session = { id: string; title: string; messages: { id: string; role: string; text: string }[]; proposals: Proposal[] };

const KIND: Record<string, string> = {
  account: "New account",
  income_source: "Income source",
  commitment: "Commitment",
  bnpl_plan: "BNPL plan",
  transaction: "Transaction",
  unknown: "Unreadable suggestion",
};
const ACTION: Record<string, string> = {
  spend: "Spending",
  refund: "Refund",
  transfer: "Transfer between my accounts",
  ewallet_reload: "eWallet reload",
  card_repayment: "Credit card payment",
  loan_repayment: "Loan payment",
  shared_purchase: "Shared purchase",
  reimbursement_received: "Someone paying me back",
  money_from_unknown: "Money from an unknown source",
  other_income: "Other income",
};
const HIDDEN = new Set(["no_opening_balance", "allow_duplicate", "is_islamic", "action"]);

export default function AssistantPage() {
  const settings = useApi<any>("/settings");
  const list = useApi<{ id: string; title: string }[]>("/assistant/sessions");
  const [sid, setSid] = useState<string | null>(null);
  const [s, setS] = useState<Session | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    if (sid) api<Session>(`/assistant/sessions/${sid}`).then(setS).catch(() => setS(null));
  }, [sid]);

  const run = async (fn: () => Promise<any>) => {
    setErr(null);
    setBusy(true);
    try {
      const out = await fn();
      if (out?.messages) setS(out);
      else if (out?.session) setS(out.session);
      else if (sid) setS(await api<Session>(`/assistant/sessions/${sid}`));
      return out;
    } catch (x) {
      setErr((x as ApiError).problem?.detail ?? "Something went wrong. Nothing was saved.");
      if (sid) setS(await api<Session>(`/assistant/sessions/${sid}`).catch(() => s));
    } finally {
      setBusy(false);
    }
  };

  const aiOn = settings.data?.ai_enabled;
  const send = async () => {
    let id = sid;
    if (!id) {
      const n = await api<Session>("/assistant/sessions", { method: "POST" });
      id = n.id;
      setSid(id);
      list.reload();
    }
    const msg = text;
    setText("");
    await run(() => api(`/assistant/sessions/${id}/messages`, { method: "POST", body: { text: msg } }));
  };
  const eligible = (s?.proposals ?? []).filter((p) => p.confirm_all).length;

  return (
    <>
      <PageHeader
        title="Assistant"
        subtitle="Describe your accounts or a transaction in plain words. Claude drafts cards; nothing is saved until you confirm each one."
      />
      {settings.data && !aiOn && (
        <div className="mb-4">
          <Alert tone="info">
            The assistant needs AI, which is off{settings.data.ai_available ? "" : " on this server (no API key configured)"}. Nothing is sent to Claude. Every
            manual screen works as usual — <Link href="/settings" className="font-semibold text-brand">Settings</Link>.
          </Alert>
        </div>
      )}
      {err && (
        <div className="mb-4">
          <Alert tone="danger">{err}</Alert>
        </div>
      )}
      {note && (
        <div className="mb-4">
          <Alert tone="info">{note}</Alert>
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-[14rem_minmax(0,1fr)]">
        <Card title="Conversations">
          <Button size="sm" variant="secondary" onClick={() => { setSid(null); setS(null); }}>
            New conversation
          </Button>
          <ul className="mt-3 space-y-1 text-sm">
            {(list.data ?? []).map((c) => (
              <li key={c.id} className="flex items-center justify-between gap-2">
                <button className={c.id === sid ? "font-semibold text-brand" : "text-left hover:underline"} onClick={() => setSid(c.id)}>
                  {c.title}
                </button>
                <button
                  aria-label={`Delete ${c.title}`}
                  className="text-xs text-muted hover:text-danger"
                  onClick={async () => {
                    if (!confirm("Delete this conversation? Anything you confirmed stays in Finsight.")) return;
                    await api(`/assistant/sessions/${c.id}`, { method: "DELETE" });
                    if (c.id === sid) { setSid(null); setS(null); }
                    list.reload();
                  }}
                >
                  delete
                </button>
              </li>
            ))}
          </ul>
        </Card>
        <div className="space-y-4">
          <Card title={s?.title ?? "New conversation"}>
            <ul className="space-y-2 text-sm">
              {(s?.messages ?? []).map((m) => (
                <li key={m.id} className={m.role === "owner" ? "text-right" : ""}>
                  <span className={m.role === "owner" ? "inline-block rounded-lg bg-brand-soft px-3 py-1.5" : m.role === "notice" ? "inline-block rounded-lg bg-warn/10 px-3 py-1.5 text-xs" : "inline-block rounded-lg bg-surface-2 px-3 py-1.5"}>
                    {m.text}
                  </span>
                </li>
              ))}
              {!s?.messages?.length && <li className="text-muted">e.g. “I have a Maybank savings ending 1234 with RM4,200 on 1 Oct, and a TNG eWallet with RM30.” · “Reloaded TNG RM50 from my AMEX yesterday.”</li>}
            </ul>
            <div className="mt-3 flex gap-2">
              <Input
                aria-label="Message"
                value={text}
                disabled={!aiOn || busy}
                placeholder={aiOn ? "Type here…" : "AI is off"}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && text.trim() && send()}
              />
              <Button disabled={!aiOn || busy || !text.trim()} onClick={send}>
                Send
              </Button>
            </div>
            <p className="mt-2 text-xs text-muted">Don&apos;t type passwords, PINs, keys or full card numbers — they are removed before anything is saved or sent.</p>
          </Card>
          {eligible > 1 && (
            <Button
              variant="secondary"
              disabled={busy}
              onClick={async () => {
                const out = await run(() => api(`/assistant/sessions/${sid}/confirm-all`, { method: "POST", idempotent: true }));
                if (out) setNote(`Confirmed ${out.confirmed.length} setup card(s). ${out.skipped.length ? `${out.skipped.length} still need you individually.` : ""}`);
              }}
            >
              Confirm all {eligible} ready setup cards
            </Button>
          )}
          {(s?.proposals ?? []).map((p) => (
            <ProposalCard key={p.id} p={p} busy={busy} run={run} />
          ))}
        </div>
      </div>
    </>
  );
}

function ProposalCard({ p, busy, run }: { p: Proposal; busy: boolean; run: (fn: () => Promise<any>) => Promise<any> }) {
  const accounts = useAccounts();
  const [edits, setEdits] = useState<Record<string, string>>({});
  const name = (v: any) => accounts.data?.find((a) => a.id === v)?.nickname ?? v;
  const title = p.kind === "transaction" ? ACTION[p.payload.action] ?? "Transaction" : KIND[p.kind] ?? p.kind;
  const tone = p.status === "confirmed" ? "brand" : p.status === "invalid" ? "danger" : p.status === "discarded" ? "neutral" : "info";
  const pv = p.preview;
  const e = pv?.effects;
  const missing = pv?.missing ?? [];
  const save = () => run(() => api(`/assistant/proposals/${p.id}`, { method: "PATCH", body: { changes: edits } }));
  return (
    <Card title={`${title} · ${p.ref}`} action={<Badge tone={tone as any}>{p.status === "draft" ? "Draft — not saved" : p.status}</Badge>}>
      {p.why && <p className="mb-2 text-xs text-muted">From your words: “{p.why}”</p>}
      {Object.entries(p.payload)
        .filter(([k, v]) => !HIDDEN.has(k) && v !== null && v !== "" && !(Array.isArray(v) && !v.length))
        .map(([k, v]) => (
          <Row key={k} label={k.replace(/_/g, " ")} value={typeof v === "object" ? JSON.stringify(v) : k.endsWith("account") ? name(v) : String(v)} />
        ))}
      {p.status === "invalid" && <Alert tone="danger">Claude&apos;s suggestion couldn&apos;t be used ({p.error?.detail}). Nothing was saved — rephrase or enter it manually.</Alert>}
      {p.status === "draft" && (
        <div className="mt-3 space-y-3">
          {missing.length > 0 && (
            <div className="rounded-lg border border-line p-3">
              <p className="mb-2 text-sm font-medium">You didn&apos;t say — fill these in (nothing is guessed):</p>
              <div className="grid gap-2 sm:grid-cols-2">
                {missing.filter((f) => !f.includes("must")).map((f) => (
                  <Field key={f} label={f.replace(/_/g, " ")}>
                    <Input aria-label={f} type={f.includes("date") ? "date" : "text"} value={edits[f] ?? ""} onChange={(ev) => setEdits({ ...edits, [f]: ev.target.value })} />
                  </Field>
                ))}
              </div>
              {p.kind === "account" && missing.includes("opening_balance") && (
                <label className="mt-2 flex items-center gap-2 text-xs">
                  <input type="checkbox" onChange={(ev) => run(() => api(`/assistant/proposals/${p.id}`, { method: "PATCH", body: { changes: { no_opening_balance: ev.target.checked } } }))} />
                  This account starts at RM0 (no opening balance)
                </label>
              )}
              <div className="mt-2">
                <Button size="sm" variant="secondary" disabled={busy || !Object.keys(edits).length} onClick={save}>
                  Save
                </Button>
              </div>
            </div>
          )}
          {pv?.blocked_by?.length ? <Alert tone="warn">Confirm {pv.blocked_by.join(", ")} first — this card uses it.</Alert> : null}
          {pv?.problem && (
            <Alert tone="warn">
              {pv.problem.detail}
              {pv.problem.code === "possible_duplicate" && (
                <label className="mt-2 flex items-center gap-2">
                  <input type="checkbox" onChange={() => run(() => api(`/assistant/proposals/${p.id}`, { method: "PATCH", body: { changes: { allow_duplicate: true } } }))} />
                  This is a separate transaction
                </label>
              )}
            </Alert>
          )}
          {pv?.ready && e && (
            <div className="rounded-lg bg-surface-2 p-3 text-sm">
              <p className="mb-1 font-medium">If you confirm:</p>
              {e.gross_amount && <Row label="Gross amount" value={<Money value={e.gross_amount} />} />}
              {p.kind === "transaction" && <Row label="Your personal expense" value={<Money value={e.personal_expense} />} strong />}
              {e.accounts.map((a) => <Row key={a.account} label={a.account} value={<Money value={a.change} sign />} />)}
              {e.liabilities.map((l) => <Row key={l.account} label={`${l.account} — you owe`} value={<Money value={l.owed_change} sign />} />)}
              {e.receivables.map((r) => <Row key={r.name} label={`${r.name} — owed to you`} value={<Money value={r.change} sign />} />)}
              {e.other.map((o) => <Row key={o.name} label={o.name} value={<Money value={o.change} sign />} />)}
            </div>
          )}
          <div className="flex gap-2">
            <Button disabled={busy || !pv?.ready} onClick={() => run(() => api(`/assistant/proposals/${p.id}/confirm`, { method: "POST", idempotent: true }))}>
              Confirm
            </Button>
            <Button variant="ghost" disabled={busy} onClick={() => run(() => api(`/assistant/proposals/${p.id}/discard`, { method: "POST" }))}>
              Discard
            </Button>
          </div>
        </div>
      )}
      {p.status === "confirmed" && <p className="mt-2 text-sm text-muted">Saved through the normal Finsight rules.</p>}
    </Card>
  );
}
