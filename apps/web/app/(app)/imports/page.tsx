"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { AccountSelect, useAccounts } from "@/components/pickers";
import { Alert, Badge, Button, Card, Empty, Field, Input, Modal, PageHeader, Select } from "@/components/ui";
import { api, ApiError, upload, useApi } from "@/lib/api";
import { shortDate } from "@/lib/format";

type Doc = {
  id: string;
  name: string;
  kind: string;
  mime: string;
  pages: number | null;
  encrypted: boolean;
  working_copy: boolean;
  status: string;
  tier: string | null;
  parser_id: string | null;
  account_id: string | null;
  ai_consent: string;
  ai_calls: number;
  error_code: string | null;
  error_detail: string | null;
  notes: { outcome?: string; ocr_language?: string; parse_error?: string };
  uploaded_at: string;
  statement_id: string | null;
  payslip_id: string | null;
};

const STATUS: Record<string, { label: string; tone: "neutral" | "brand" | "warn" | "danger" | "info" }> = {
  uploaded: { label: "Queued", tone: "info" },
  extracting: { label: "Reading…", tone: "info" },
  staged: { label: "Ready to review", tone: "brand" },
  drift: { label: "Layout may have changed", tone: "warn" },
  needs_manual: { label: "Needs manual entry", tone: "warn" },
  awaiting_ai_consent: { label: "Waiting for your decision", tone: "warn" },
  posted: { label: "Posted", tone: "neutral" },
  rejected: { label: "Rejected", tone: "neutral" },
  failed: { label: "Failed", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

const TIER: Record<string, string> = {
  T0: "CSV",
  T1: "PDF text",
  T2: "Local OCR",
  T3: "AI",
  T4: "Manual",
};

export default function ImportsPage() {
  const docs = useApi<Doc[]>("/documents");
  const cfg = useApi<{
    ai_allowed: boolean;
    remember_password_available: boolean;
    max_mb: number;
    max_pages: number;
    document_reading: string;
    ai_destination: string;
    ai_max_pages: number;
  }>(
    "/imports/settings",
  );
  const busy = (docs.data ?? []).some((d) => d.status === "uploaded" || d.status === "extracting");
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(docs.reload, 2000);
    return () => clearInterval(t);
  }, [busy, docs.reload]);

  return (
    <>
      <PageHeader
        title="Statements & imports"
        subtitle="Upload bank, card and eWallet statements and payslips. Finsight reads them on this server, checks them, and nothing reaches your ledger until you accept it."
      />
      <UploadCard onDone={docs.reload} cfg={cfg.data} />
      <h2 className="mb-2 mt-6 text-sm font-semibold text-muted">Your documents</h2>
      {docs.data && docs.data.length === 0 ? (
        <Empty title="No documents yet">PDF (including password-protected), CSV, PNG or JPEG.</Empty>
      ) : (
        <Card className="p-0 sm:p-0">
          <ul className="divide-y divide-line">
            {(docs.data ?? []).map((d) => (
              <DocRow key={d.id} d={d} aiAllowed={!!cfg.data?.ai_allowed} reload={docs.reload} />
            ))}
          </ul>
        </Card>
      )}
    </>
  );
}

function UploadCard({ onDone, cfg }: { onDone: () => void; cfg: any }) {
  const accounts = useAccounts();
  const file = useRef<HTMLInputElement>(null);
  const [account, setAccount] = useState("");
  const [password, setPassword] = useState("");
  const [remember, setRemember] = useState(false);
  const [reading, setReading] = useState<string | null>(null);
  const mode = reading ?? (cfg?.ai_allowed ? cfg?.document_reading : "local") ?? "local";
  const [needPw, setNeedPw] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [sending, setSending] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const f = file.current?.files?.[0];
    if (!f) return setErr("Choose a file.");
    const form = new FormData();
    form.append("file", f);
    if (account) form.append("account_id", account);
    if (password) form.append("password", password);
    if (remember) form.append("remember_password", "true");
    form.append("reading", mode);
    setSending(true);
    setErr(null);
    try {
      await upload("/documents", form);
      setPassword("");
      setNeedPw(false);
      if (file.current) file.current.value = "";
      onDone();
    } catch (x) {
      const p = (x as ApiError).problem;
      if (p?.code === "pdf_password_required" || p?.code === "pdf_password_wrong") setNeedPw(true);
      setErr(p?.detail ?? "Upload failed.");
    } finally {
      setSending(false);
    }
  }

  return (
    <Card title="Upload a statement">
      <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
        <Field label="File" hint={cfg ? `PDF, CSV, PNG or JPEG · up to ${cfg.max_mb} MB · ${cfg.max_pages} pages` : undefined}>
          <input ref={file} type="file" accept=".pdf,.csv,.png,.jpg,.jpeg,application/pdf,text/csv,image/png,image/jpeg" className="block w-full text-sm" />
        </Field>
        <Field label="Account (optional)" hint="Finsight matches the account by its last 4 digits when it can.">
          <AccountSelect accounts={accounts.data} kinds={["bank", "credit_card", "ewallet", "cash"]} value={account} onChange={setAccount} placeholder="Detect automatically" />
        </Field>
        {(needPw || password) && (
          <Field label="PDF password" hint="Used once on the Finsight server to open the file, then discarded.">
            <Input type="password" autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} />
          </Field>
        )}
        {(needPw || password) && cfg?.remember_password_available && (
          <label className="flex items-center gap-2 self-end pb-2 text-sm">
            <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
            Remember this password for this bank (stored encrypted)
          </label>
        )}
        <Field
          label="How to read it"
          hint={
            mode === "local"
              ? "Bank parser or OCR on this machine. Nothing leaves the server."
              : `Pages are sent to ${cfg?.ai_destination ?? "the AI"} (up to ${cfg?.ai_max_pages ?? 20} pages). ` +
                (mode === "ai_ocr"
                  ? "Your machine also reads all text on every page; the AI's rows are compared with it and any disagreement is flagged for review."
                  : "No OCR. The result is checked like any statement and reviewed before posting.")
          }
        >
          <Select value={mode} onChange={(e) => setReading(e.target.value)} aria-label="How to read it">
            <option value="local">On this machine (parser / OCR)</option>
            <option value="ai" disabled={!cfg?.ai_allowed}>Read with AI (no OCR)</option>
            <option value="ai_ocr" disabled={!cfg?.ai_allowed}>AI + OCR cross-check</option>
          </Select>
        </Field>
        <div className="flex items-end gap-2 sm:col-span-2">
          <Button disabled={sending}>{sending ? "Uploading…" : "Upload"}</Button>
          {!needPw && !password && (
            <button type="button" className="text-sm text-brand" onClick={() => setNeedPw(true)}>
              My PDF has a password
            </button>
          )}
        </div>
        {err && (
          <div className="sm:col-span-2">
            <Alert tone="danger">{err}</Alert>
          </div>
        )}
      </form>
    </Card>
  );
}

function DocRow({ d, aiAllowed, reload }: { d: Doc; aiAllowed: boolean; reload: () => void }) {
  const [consent, setConsent] = useState(false);
  const [manual, setManual] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const s = STATUS[d.status] ?? { label: d.status, tone: "neutral" as const };
  const act = async (path: string, body?: unknown) => {
    setErr(null);
    try {
      await api(path, { method: "POST", body: body ?? {} });
      reload();
    } catch (x) {
      setErr((x as ApiError).problem.detail);
    }
  };
  const canAI = aiAllowed && ["drift", "awaiting_ai_consent"].includes(d.status) && d.mime !== "text/csv";
  return (
    <li className="px-4 py-3">
      <div className="flex flex-wrap items-center gap-3">
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium">{d.name}</p>
          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-muted">
            <Badge tone={s.tone}>{s.label}</Badge>
            {d.tier && <Badge>{TIER[d.tier]}</Badge>}
            {d.encrypted && <Badge tone="info">Password-protected</Badge>}
            {d.ai_calls > 0 && <Badge tone="warn">Sent to Claude</Badge>}
            <span>{shortDate(d.uploaded_at?.slice(0, 10))}</span>
            {d.pages ? <span>· {d.pages} page(s)</span> : null}
          </div>
          {d.status === "drift" && (
            <p className="mt-1 text-xs text-warn">
              Finsight knows this bank&apos;s layout but this document didn&apos;t read cleanly. Review the rows, enter them by hand, or wait for a parser fix.
              {aiAllowed ? " You can also choose to send it to Claude." : ""}
            </p>
          )}
          {d.status === "needs_manual" && <p className="mt-1 text-xs text-warn">No parser recognises this layout{aiAllowed ? "" : " and AI is off"}. Enter the rows by hand.</p>}
          {d.error_detail && <p className="mt-1 text-xs text-danger">{d.error_detail}</p>}
          {err && <p className="mt-1 text-xs text-danger">{err}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          {d.payslip_id && (
            <Link href={`/imports/payslips/${d.payslip_id}`}>
              <Button size="sm" variant={d.status === "posted" ? "secondary" : "primary"}>
                {d.status === "posted" ? "View payslip" : "Review payslip"}
              </Button>
            </Link>
          )}
          {d.statement_id && (
            <Link href={`/imports/${d.statement_id}`}>
              <Button size="sm" variant={d.status === "posted" ? "secondary" : "primary"}>
                {d.status === "posted" ? "View" : "Review"}
              </Button>
            </Link>
          )}
          {canAI && (
            <Button size="sm" variant="secondary" onClick={() => setConsent(true)}>
              Send to Claude…
            </Button>
          )}
          {!d.statement_id && !d.payslip_id && ["needs_manual", "drift", "failed", "awaiting_ai_consent", "cancelled"].includes(d.status) && (
            <Button size="sm" variant="secondary" onClick={() => setManual(true)}>
              Enter manually
            </Button>
          )}
          {["failed", "cancelled", "needs_manual", "drift"].includes(d.status) && (
            <Button size="sm" variant="ghost" onClick={() => act(`/documents/${d.id}/retry`)}>
              Retry
            </Button>
          )}
          {["uploaded", "extracting"].includes(d.status) && (
            <Button size="sm" variant="ghost" onClick={() => act(`/documents/${d.id}/cancel`)}>
              Cancel
            </Button>
          )}
          {d.status !== "posted" && (
            <Button
              size="sm"
              variant="ghost"
              onClick={async () => {
                if (!confirm("Delete this document and its unposted rows?")) return;
                await api(`/documents/${d.id}`, { method: "DELETE" }).catch((x) => setErr((x as ApiError).problem.detail));
                reload();
              }}
            >
              Delete
            </Button>
          )}
        </div>
      </div>
      <Modal open={consent} onClose={() => setConsent(false)} title="Send this document to Claude?">
        <div className="space-y-3 text-sm">
          <Alert tone="warn">
            This sends the full document ({d.pages ?? "?"} page(s), {d.kind.replace("_", " ")}) to Anthropic&apos;s Claude API to read it. The PDF password is never sent.
            Claude only reads the rows; Finsight checks them like any other statement and nothing is posted until you accept it.
          </Alert>
          {d.status === "drift" && <p>Finsight recognises this bank&apos;s layout, so it is only sent with your explicit approval for this document.</p>}
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => act(`/documents/${d.id}/ai-consent`, { approve: false }).then(() => setConsent(false))}>
              Don&apos;t send
            </Button>
            <Button onClick={() => act(`/documents/${d.id}/ai-consent`, { approve: true }).then(() => setConsent(false))}>Send this document</Button>
          </div>
        </div>
      </Modal>
      <ManualModal open={manual} onClose={() => setManual(false)} doc={d} />
    </li>
  );
}

function ManualModal({ open, onClose, doc }: { open: boolean; onClose: () => void; doc: Doc }) {
  const accounts = useAccounts();
  const [f, setF] = useState({ account_id: doc.account_id ?? "", period_start: "", period_end: "", opening_balance: "", closing_balance: "" });
  const [err, setErr] = useState<string | null>(null);
  async function go() {
    try {
      const body: any = { account_id: f.account_id };
      for (const k of ["period_start", "period_end", "opening_balance", "closing_balance"] as const) if (f[k]) body[k] = f[k];
      const st = await api(`/documents/${doc.id}/manual-statement`, { method: "POST", body });
      window.location.href = `/imports/${st.id}`;
    } catch (x) {
      setErr((x as ApiError).problem.detail);
    }
  }
  return (
    <Modal open={open} onClose={onClose} title="Enter this statement by hand">
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <Field label="Account">
            <AccountSelect accounts={accounts.data} kinds={["bank", "credit_card", "ewallet", "cash"]} value={f.account_id} onChange={(v) => setF({ ...f, account_id: v })} />
          </Field>
        </div>
        <Field label="Period from">
          <Input type="date" value={f.period_start} onChange={(e) => setF({ ...f, period_start: e.target.value })} />
        </Field>
        <Field label="Period to">
          <Input type="date" value={f.period_end} onChange={(e) => setF({ ...f, period_end: e.target.value })} />
        </Field>
        <Field label="Opening balance (if printed)">
          <Input inputMode="decimal" value={f.opening_balance} onChange={(e) => setF({ ...f, opening_balance: e.target.value })} />
        </Field>
        <Field label="Closing balance (if printed)">
          <Input inputMode="decimal" value={f.closing_balance} onChange={(e) => setF({ ...f, closing_balance: e.target.value })} />
        </Field>
        {err && (
          <div className="sm:col-span-2">
            <Alert tone="danger">{err}</Alert>
          </div>
        )}
        <div className="flex justify-end sm:col-span-2">
          <Button disabled={!f.account_id} onClick={go}>
            Continue to rows
          </Button>
        </div>
      </div>
    </Modal>
  );
}
