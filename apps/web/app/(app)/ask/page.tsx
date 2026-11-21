"use client";

import Link from "next/link";
import { ProposalCard, type Proposal } from "@/components/drafts";
import { useState } from "react";
import { Alert, Badge, Button, Card, Field, Input, PageHeader, Row } from "@/components/ui";
import { api, ApiError, upload, useApi } from "@/lib/api";

type Ask = {
  id: string;
  title: string;
  records_consent: { scopes: string[]; descriptions: boolean; at: string } | null;
  pending_scopes: string[];
  confirm_all_available?: number;
  destination?: string;
  scopes: Record<string, string>;
  messages: { id: string; role: string; text: string; answer: any; drafts?: Proposal[] }[];
  attachments: any[];
  shared: { message_id: string | null; kind: string; name: string; detail: string | null; chars: number }[];
};

export default function AskPage() {
  const settings = useApi<any>("/settings");
  const list = useApi<any[]>("/assistant/sessions");
  const [sid, setSid] = useState<string | null>(null);
  const [s, setS] = useState<Ask | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const aiOn = settings.data?.ai_enabled;

  const load = async (id: string) => setS(await api<Ask>(`/assistant/ask/sessions/${id}`));

  const run = async (fn: () => Promise<any>) => {
    setErr(null);
    setBusy(true);
    try {
      const out = await fn();
      if (out?.messages) setS(out);
      else if (sid) await load(sid);
    } catch (x) {
      setErr((x as ApiError).problem?.detail ?? "Something went wrong. Nothing was changed.");
    } finally {
      setBusy(false);
    }
  };
  const ensure = async () => {
    if (sid) return sid;
    const n = await api<Ask>("/assistant/ask/sessions", { method: "POST" });
    setSid(n.id);
    setS(n);
    list.reload();
    return n.id;
  };
  const send = () => run(async () => {
    const id = await ensure();
    const q = text;
    setText("");
    return api(`/assistant/ask/sessions/${id}/messages`, { method: "POST", body: { text: q } });
  });

  return (
    <>
      <PageHeader
        title="AI assistant"
        subtitle="Ask about your money or attached documents, or tell it what to record. Finsight's own figures are the facts; anything to save becomes a draft that you confirm."
      />
      {settings.data && !aiOn && (
        <div className="mb-4">
          <Alert tone="info">The AI assistant needs AI, which is off — nothing is sent anywhere. Attached documents are still read on this machine. <Link href="/settings" className="font-semibold text-brand">Settings</Link></Alert>
        </div>
      )}
      {err && <div className="mb-4"><Alert tone="danger">{err}</Alert></div>}
      <div className="grid gap-4 lg:grid-cols-[15rem_minmax(0,1fr)_20rem]">
        <Card title="Conversations">
          <Button size="sm" variant="secondary" disabled={busy} onClick={() => { setSid(null); setS(null); }}>New conversation</Button>
          <ul className="mt-3 space-y-1 text-sm">
            {(list.data ?? []).filter((c) => c.mode === "ask").map((c) => (
              <li key={c.id} className="flex items-center justify-between gap-2">
                <button disabled={busy} className={c.id === sid ? "font-semibold text-brand" : "text-left hover:underline"} onClick={() => run(async () => {
                  const out = await api<Ask>(`/assistant/ask/sessions/${c.id}`);
                  setSid(c.id);
                  return out;
                })}>{c.title}</button>
                <button disabled={busy} className="text-xs text-muted hover:text-danger" onClick={async () => {
                  if (!confirm("Delete this conversation and its analysis-only attachments? Imported documents stay.")) return;
                  await api(`/assistant/sessions/${c.id}`, { method: "DELETE" });
                  if (c.id === sid) { setSid(null); setS(null); }
                  list.reload();
                }}>delete</button>
              </li>
            ))}
          </ul>
          {(list.data ?? []).some((c) => c.mode !== "ask") && (
            <Link href="/assistant" className="mt-3 block text-xs text-muted hover:underline">Earlier assistant conversations →</Link>
          )}
        </Card>

        <div className="space-y-4">
          {(s?.messages ?? []).map((m) => (m.role === "owner" ? (
            <div key={m.id} className="text-right"><span className="inline-block rounded-lg bg-brand-soft px-3 py-1.5 text-sm">{m.text}</span></div>
          ) : m.role === "notice" ? (
            <p key={m.id} className="text-xs text-warn">{m.text}</p>
          ) : (
            <div key={m.id} className="space-y-3">
              <AnswerCard m={m} sid={s!.id} shared={s!.shared.filter((x) => x.message_id === m.id)} />
              {(m.drafts ?? []).map((p: Proposal) => (
                <ProposalCard key={p.id} p={p} busy={busy} run={run} />
              ))}
            </div>
          )))}
          {!!s?.confirm_all_available && (
            <Button
              variant="secondary"
              disabled={busy}
              onClick={() => run(() => api(`/assistant/sessions/${s!.id}/confirm-all`, { method: "POST", idempotent: true }))}
            >
              Confirm all {s.confirm_all_available} complete setup card(s)
            </Button>
          )}
          {!s?.messages?.length && (
            <p className="text-sm text-muted">
              Ask: “Can I afford a RM3,000 laptop on EPP?” · “Compare my payslip with my bank deposit.”
              <br />
              Record: “Add my Maybank savings, balance RM2,000 today” · “I paid RM60 for coffee on my AMEX, split with Ben (RM48 his).”
            </p>
          )}
          <div className="flex gap-2">
            <Input aria-label="Question" value={text} disabled={!aiOn || busy} placeholder={aiOn ? "Ask a question or describe what to record…" : "AI is off"} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Enter" && text.trim() && send()} />
            <Button disabled={!aiOn || busy || !text.trim()} onClick={send}>{busy ? "Thinking…" : "Send"}</Button>
          </div>
        </div>

        <div className="space-y-4">
          <Consent s={s} ensure={ensure} run={run} />
          <Attachments s={s} ensure={ensure} run={run} />
        </div>
      </div>
    </>
  );
}

function Consent({ s, ensure, run }: { s: Ask | null; ensure: () => Promise<string>; run: (fn: () => Promise<any>) => Promise<void> }) {
  const scopes = s?.scopes ?? {
    position: "Balances, net worth and spendable cash", spending: "Spending by month and category", forecast: "Forecast, until payday and affordability checks",
    debts: "Debts, card bills, minimums and loans", budgets: "Budgets, savings goals and reviews", transactions: "Individual transactions (date, amount, category, account nickname)",
  };
  const current = s?.records_consent?.scopes ?? [];
  const [sel, setSel] = useState<string[] | null>(null);
  const [desc, setDesc] = useState<boolean | null>(null);
  const chosen = sel ?? current;
  const descriptions = desc ?? !!s?.records_consent?.descriptions;
  return (
    <Card title="What the AI may see" action={<Badge tone={current.length ? "warn" : "neutral"}>{current.length ? "Shared" : "Nothing shared"}</Badge>}>
      {s?.destination && <p className="mb-2 text-xs text-muted">Anything you allow is sent to <span className="font-medium text-ink">{s.destination}</span>.</p>}
      {(s?.pending_scopes ?? []).length > 0 && (
        <div className="mb-2"><Alert tone="info">The AI asked for: {s!.pending_scopes.map((p) => scopes[p]).join(", ")}. Tick it below to allow it.</Alert></div>
      )}
      <div className="space-y-1 text-sm">
        {Object.entries(scopes).map(([k, label]) => (
          <label key={k} className="flex items-start gap-2">
            <input type="checkbox" checked={chosen.includes(k)} onChange={(e) => setSel(e.target.checked ? [...chosen, k] : chosen.filter((x) => x !== k))} />
            {label}
          </label>
        ))}
        <label className="mt-1 flex items-start gap-2 text-xs">
          <input type="checkbox" checked={descriptions} disabled={!chosen.includes("transactions")} onChange={(e) => setDesc(e.target.checked)} />
          Include transaction descriptions / merchant names (card and account numbers are always removed)
        </label>
      </div>
      <div className="mt-2 flex gap-2">
        <Button size="sm" onClick={() => run(async () => {
          const id = await ensure();
          const out = await api(`/assistant/ask/sessions/${id}/consent`, { method: "PUT", body: { scopes: chosen, descriptions: descriptions && chosen.includes("transactions") } });
          setSel(null);
          setDesc(null);
          return out;
        })}>Save</Button>
        {current.length > 0 && <Button size="sm" variant="ghost" onClick={() => run(() => api(`/assistant/ask/sessions/${s!.id}/consent`, { method: "DELETE" }))}>Revoke all</Button>}
      </div>
      <p className="mt-2 text-xs text-muted">For this conversation only. Anything not ticked is never sent — the AI has to ask.</p>
    </Card>
  );
}

function Attachments({ s, ensure, run }: { s: Ask | null; ensure: () => Promise<string>; run: (fn: () => Promise<any>) => Promise<void> }) {
  const [pw, setPw] = useState("");
  const add = async (f: File | undefined) => {
    if (!f) return;
    await run(async () => {
      const id = await ensure();
      const form = new FormData();
      form.append("file", f);
      if (pw) form.append("password", pw);
      await upload(`/assistant/ask/sessions/${id}/attachments`, form);
      return api<Ask>(`/assistant/ask/sessions/${id}`);
    });
    setPw("");
  };
  return (
    <Card title="Documents in this conversation">
      <Field label="Attach PDF, CSV, Excel or a photo" hint="Read on this machine first. Nothing is sent until you allow it below.">
        <input aria-label="Attach file" type="file" accept=".pdf,.csv,.xlsx,.png,.jpg,.jpeg" className="text-sm" onChange={(e) => add(e.target.files?.[0])} />
      </Field>
      <Field label="PDF password (if any — not saved)"><Input type="password" value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
      <ul className="mt-2 space-y-3">
        {(s?.attachments ?? []).map((a) => (
          <li key={a.id} className="rounded-lg border border-line p-2 text-sm">
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium">{a.ref} · {a.name}</span>
              <Badge tone={a.kind === "document" ? "neutral" : "info"}>{a.kind}</Badge>
            </div>
            {a.readiness && <p className={a.readiness === "failed" ? "text-xs text-danger" : "text-xs text-muted"}>Finsight's checks: {a.readiness === "ready" ? "all pass" : a.readiness === "failed" ? "some fail — figures may be wrong" : a.readiness}</p>}
            {a.ledger_comparison && <p className={a.ledger_comparison.agrees ? "text-xs text-muted" : "text-xs text-warn"}>Document says RM{a.ledger_comparison.document_says}; Finsight records RM{a.ledger_comparison.finsight_records} for {a.ledger_comparison.account} on {a.ledger_comparison.on}.</p>}
            {a.already_in_records && <p className="text-xs text-muted">Already in your records.</p>}
            {a.sheets && <p className="text-xs text-muted">Sheets: {a.sheets.join(", ")}</p>}
            {a.notes.map((n: string) => <p key={n} className="text-xs text-muted">{n}</p>)}
            <label className="mt-1 flex items-center gap-2 text-xs">
              <input type="checkbox" checked={a.consent_figures} onChange={(e) => run(() => api(`/assistant/attachments/${a.id}/consent`, { method: "PUT", body: { figures: e.target.checked, content: a.consent_content } }))} />
              Let the AI read its figures / rows
            </label>
            <label className="flex items-center gap-2 text-xs">
              <input type="checkbox" checked={a.consent_content} onChange={(e) => run(() => api(`/assistant/attachments/${a.id}/consent`, { method: "PUT", body: { figures: a.consent_figures, content: e.target.checked } }))} />
              Let the AI read its page text and images
            </label>
            <div className="mt-1 flex gap-2">
              {a.importable && (
                <Button size="sm" variant="secondary" onClick={() => {
                  const p = a.name.toLowerCase().endsWith(".pdf") ? prompt("PDF password, if it has one (not saved):") ?? "" : "";
                  run(() => api(`/assistant/attachments/${a.id}/import`, { method: "POST", body: { password: p || null } }));
                }}>Import into my records</Button>
              )}
              {a.purpose === "imported" && <Link href="/imports" className="text-xs font-semibold text-brand">In Statements & imports →</Link>}
              <Button size="sm" variant="ghost" onClick={() => run(() => api(`/assistant/attachments/${a.id}`, { method: "DELETE" }))}>Remove</Button>
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function AnswerCard({ m, sid, shared }: { m: any; sid: string; shared: any[] }) {
  const a = m.answer;
  if (!a) return <Card><p className="text-sm">{m.text}</p></Card>;
  return (
    <Card>
      {a.facts.length > 0 && (
        <div className="mb-2">
          <p className="text-xs font-semibold text-brand">From your records (Finsight)</p>
          {a.facts.map((f: any, i: number) => <p key={i} className="text-sm">{f.text} <Badge tone="brand">{f.basis}</Badge></p>)}
        </div>
      )}
      {a.estimates.length > 0 && (
        <div className="mb-2">
          <p className="text-xs font-semibold text-warn">Finsight estimates / projections</p>
          {a.estimates.map((f: any, i: number) => <p key={i} className="text-sm">{f.text} <Badge tone="warn">Estimate</Badge></p>)}
        </div>
      )}
      {a.document_findings.length > 0 && (
        <div className="mb-2">
          <p className="text-xs font-semibold">From your documents — not verified</p>
          {a.document_findings.map((f: any, i: number) => <p key={i} className="text-sm">{f.text} <span className="text-xs text-muted">({f.doc_ref} {f.doc_name}{f.location ? `, ${f.location}` : ""})</span></p>)}
        </div>
      )}
      {a.interpretation && (
        <div className="mb-2 rounded-lg bg-surface-2 p-2">
          <p className="text-xs font-semibold text-muted">AI interpretation</p>
          <p className="text-sm">{a.interpretation}</p>
        </div>
      )}
      {a.not_checked.length > 0 && (
        <div className="mb-2"><Alert tone="warn">Not checked by Finsight (treat with care): {a.not_checked.map((x: any) => x.text).join(" · ")}</Alert></div>
      )}
      {a.suggestions.length > 0 && (
        <div className="mb-2 text-sm">
          <p className="text-xs font-semibold">Suggestions</p>
          {a.suggestions.map((x: any, i: number) => (
            <p key={i}>• {x.text}{x.draft_id && <> — <Link href="/assistant" className="text-brand">draft saved, confirm it in Assistant</Link></>}{x.import_attachment && <> — use “Import into my records” on {x.import_attachment}</>}</p>
          ))}
        </div>
      )}
      {shared.length > 0 && (
        <details className="text-xs text-muted">
          <summary>What was shared with the AI for this answer</summary>
          {shared.map((x, i) => <Row key={i} label={`${x.kind}: ${x.name}`} value={x.detail ?? `${x.chars} characters`} />)}
        </details>
      )}
      <span className="hidden">{sid}</span>
    </Card>
  );
}
