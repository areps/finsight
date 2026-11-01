"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { CategorySelect, useAccounts } from "@/components/pickers";
import { Alert, Badge, Button, Card, Empty, Field, Input, Modal, Money, PageHeader, Row } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";
import { EVENT_LABEL, shortDate } from "@/lib/format";

export default function TransactionsPage() {
  return (
    <Suspense>
      <Transactions />
    </Suspense>
  );
}

function Transactions() {
  const params = useSearchParams();
  const [q, setQ] = useState("");
  const [account, setAccount] = useState("");
  const accounts = useAccounts();
  const list = useApi<any[]>(`/transactions?limit=300${q ? `&q=${encodeURIComponent(q)}` : ""}${account ? `&account_id=${account}` : ""}`);
  const [open, setOpen] = useState<string | null>(params.get("open"));

  return (
    <>
      <PageHeader
        title="Transactions"
        subtitle="Everything you've recorded, in plain terms."
        action={
          <Link href="/transactions/new">
            <Button>Add transaction</Button>
          </Link>
        }
      />
      {params.get("saved") && (
        <div className="mb-4">
          <Alert tone="brand">Saved.</Alert>
        </div>
      )}
      <div className="mb-4 flex flex-wrap gap-2">
        <Input placeholder="Search" value={q} onChange={(e) => setQ(e.target.value)} className="max-w-xs" />
        <select className="h-10 rounded-lg border border-line bg-surface px-3 text-sm" value={account} onChange={(e) => setAccount(e.target.value)}>
          <option value="">All accounts</option>
          {(accounts.data ?? []).map((a) => (
            <option key={a.id} value={a.id}>
              {a.nickname}
            </option>
          ))}
        </select>
      </div>
      {list.data && list.data.length === 0 ? (
        <Empty title="No transactions yet" action={<Link href="/transactions/new" className="font-semibold text-brand">Add your first one</Link>} />
      ) : (
        <Card className="p-0 sm:p-0">
          <ul className="divide-y divide-line">
            {(list.data ?? []).map((t) => (
              <li key={t.id}>
                <button onClick={() => setOpen(t.id)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-surface-2">
                  <div className="w-20 shrink-0 text-xs text-muted">{shortDate(t.date)}</div>
                  <div className="min-w-0 flex-1">
                    <p className={`truncate text-sm font-medium ${t.reversed ? "line-through text-muted" : ""}`}>{t.description}</p>
                    <div className="mt-0.5 flex gap-1.5">
                      <Badge tone={t.kind === "money_received_unknown" ? "warn" : t.kind === "spend" || t.kind === "shared_purchase" ? "neutral" : "info"}>
                        {EVENT_LABEL[t.kind] ?? t.kind}
                      </Badge>
                      {t.reversed && <Badge tone="danger">Reversed</Badge>}
                      <EvidenceBadge e={t.evidence} />
                    </div>
                  </div>
                  <div className="text-right">
                    <Money value={t.amount} className="text-sm font-semibold" />
                    {t.effects?.your_spending && t.effects.your_spending !== "0.00" && (
                      <p className="text-xs text-muted">
                        spending <Money value={t.effects.your_spending} />
                      </p>
                    )}
                  </div>
                </button>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Modal open={!!open} onClose={() => setOpen(null)} title="Transaction" wide>
        {open && <Detail id={open} onChanged={list.reload} />}
      </Modal>
    </>
  );
}

function Detail({ id, onChanged }: { id: string; onChanged: () => void }) {
  const ev = useApi<any>(`/transactions/${id}`);
  const [showLines, setShowLines] = useState(false);
  const [reason, setReason] = useState("");
  const [cat, setCat] = useState("");
  const [msg, setMsg] = useState<{ tone: "danger" | "brand"; text: string } | null>(null);
  const t = ev.data;
  if (!t) return <p className="text-sm text-muted">Loading…</p>;

  async function act(path: string, body: any, ok: string) {
    try {
      await api(path, { method: "POST", body });
      setMsg({ tone: "brand", text: ok });
      ev.reload();
      onChanged();
    } catch (e) {
      setMsg({ tone: "danger", text: (e as ApiError).problem.detail });
    }
  }

  return (
    <div className="space-y-4">
      <div>
        <p className="text-lg font-semibold">{t.description}</p>
        <p className="text-sm text-muted">
          {shortDate(t.date)} · {EVENT_LABEL[t.kind] ?? t.kind} {t.reversed && <Badge tone="danger">Reversed</Badge>}{" "}
          <EvidenceBadge e={t.evidence} />
        </p>
      </div>
      <Card title="Source evidence">
        {t.sources?.length ? (
          <ul className="space-y-1.5 text-sm">
            {t.sources.map((src: any, i: number) => (
              <li key={i}>
                <Link href={`/imports/${src.statement_id}`} className="font-semibold text-brand">
                  {src.document_name ?? "Statement"}
                </Link>{" "}
                · statement to {shortDate(src.period_end)} · page {src.page ?? "–"}, row {src.line_no}
                {src.link_kind === "duplicate" ? " (also on an overlapping statement)" : ""}
                {src.reconciliation_status !== "reconciled" && <> · <Badge tone="warn">{src.reconciliation_status.replace("_", " ")}</Badge></>}
                {src.printed && <p className="mt-0.5 font-mono text-xs text-muted">{src.printed.split("\n")[0]}</p>}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted">Entered in Finsight; not yet matched to a statement row.</p>
        )}
      </Card>
      <Card title="Effect">
        <Row label="Amount" value={<Money value={t.amount} />} strong />
        <Row label="Your spending" value={<Money value={t.effects.your_spending} />} />
        {Object.entries(t.effects.accounts ?? {}).map(([k, v]) => (
          <Row key={k} label={k} value={<Money value={v as string} sign />} />
        ))}
        {t.portions?.filter((p: any) => p.portion === "reimbursable").length > 0 && (
          <div className="mt-2 border-t border-line pt-2">
            <p className="mb-1 text-xs font-semibold uppercase text-muted">Others' shares</p>
            {t.portions
              .filter((p: any) => p.portion === "reimbursable")
              .map((p: any) => (
                <Row key={p.id} label={`Share ${p.amount}`} value={<span>still owed <Money value={p.outstanding} /></span>} />
              ))}
          </div>
        )}
      </Card>
      <button className="text-sm text-brand" onClick={() => setShowLines(!showLines)}>
        {showLines ? "Hide" : "Show"} ledger lines
      </button>
      {showLines &&
        t.journals.map((j: any) => (
          <div key={j.journal_id} className="rounded-lg border border-line p-3 text-xs">
            <p className="mb-1 font-semibold">
              {j.role} · {j.kind}
            </p>
            {j.lines.map((l: any) => (
              <div key={l.posting_id} className="flex justify-between gap-2 num">
                <span>
                  {l.account_code} {l.account} <span className="text-muted">({l.line_role})</span>
                </span>
                <span>{l.amount}</span>
              </div>
            ))}
          </div>
        ))}
      {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}
      {!t.reversed && (
        <div className="grid gap-4 sm:grid-cols-2">
          {(t.kind === "spend" || t.kind === "shared_purchase") && (
            <div className="space-y-2">
              <Field label="Change category">
                <CategorySelect value={cat} onChange={setCat} />
              </Field>
              <Button size="sm" variant="secondary" disabled={!cat} onClick={() => act(`/transactions/${id}/recategorise`, { category_code: cat }, "Category changed.")}>
                Change category
              </Button>
            </div>
          )}
          <div className="space-y-2">
            <Field label="Reverse (it stays in history)">
              <Input placeholder="Why? e.g. entered twice" value={reason} onChange={(e) => setReason(e.target.value)} />
            </Field>
            <div className="flex gap-2">
              <Button size="sm" variant="danger" disabled={reason.length < 3} onClick={() => act(`/transactions/${id}/reverse`, { reason }, "Reversed.")}>
                Reverse
              </Button>
              <Button size="sm" variant="secondary" onClick={() => act(`/transactions/${id}/confirm`, {}, "Marked as checked against your bank app.")}>
                I checked this
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function EvidenceBadge({ e }: { e: string }) {
  if (e === "statement") return <Badge tone="brand">From statement</Badge>;
  if (e === "partial") return <Badge tone="warn">Partly verified</Badge>;
  if (e === "unverified") return <Badge>Not verified</Badge>;
  return null;
}
