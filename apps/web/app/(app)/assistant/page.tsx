"use client";

import Link from "next/link";
import { useState } from "react";
import { ProposalCard, type Session } from "@/components/drafts";
import { Alert, Badge, Button, Card, Field, Input, Money, PageHeader, Row } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";

export default function AssistantPage() {
  const settings = useApi<any>("/settings");
  const list = useApi<{ id: string; title: string }[]>("/assistant/sessions");
  const [sid, setSid] = useState<string | null>(null);
  const [s, setS] = useState<Session | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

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
  const send = () => run(async () => {
    let id = sid;
    if (!id) {
      const n = await api<Session>("/assistant/sessions", { method: "POST" });
      id = n.id;
      setSid(id);
      list.reload();
    }
    const msg = text;
    setText("");
    return api(`/assistant/sessions/${id}/messages`, { method: "POST", body: { text: msg } });
  });
  const eligible = (s?.proposals ?? []).filter((p) => p.confirm_all).length;

  return (
    <>
      <div className="mb-4">
        <Alert tone="info">
          The assistant is now part of the <Link href="/ask" className="font-semibold text-brand">AI assistant</Link> — ask and record in one place. This page keeps your earlier setup conversations.
        </Alert>
      </div>
      <PageHeader
        title="Earlier assistant conversations"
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
          <Button size="sm" variant="secondary" disabled={busy} onClick={() => { setSid(null); setS(null); }}>
            New conversation
          </Button>
          <ul className="mt-3 space-y-1 text-sm">
            {(list.data ?? []).map((c) => (
              <li key={c.id} className="flex items-center justify-between gap-2">
                <button disabled={busy} className={c.id === sid ? "font-semibold text-brand" : "text-left hover:underline"} onClick={() => run(async () => {
                  const out = await api<Session>(`/assistant/sessions/${c.id}`);
                  setSid(c.id);
                  return out;
                })}>
                  {c.title}
                </button>
                <button
                  aria-label={`Delete ${c.title}`}
                  disabled={busy}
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
