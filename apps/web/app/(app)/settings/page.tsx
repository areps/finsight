"use client";

import { useState } from "react";
import { Alert, Badge, Button, Card, Field, Input, PageHeader, Row, Select } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";

export default function SettingsPage() {
  const s = useApi<any>("/settings");
  const sources = useApi<any[]>("/income-sources");
  const [msg, setMsg] = useState<{ tone: "brand" | "danger"; text: string } | null>(null);

  async function patch(body: any, path = "/settings") {
    try {
      await api(path, { method: "PATCH", body });
      setMsg({ tone: "brand", text: "Saved." });
      s.reload();
      sources.reload();
    } catch (e) {
      setMsg({ tone: "danger", text: (e as ApiError).problem.detail });
    }
  }
  const d = s.data;
  return (
    <>
      <PageHeader title="Settings" />
      {msg && (
        <div className="mb-4">
          <Alert tone={msg.tone}>{msg.text}</Alert>
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <BufferCard d={d} patch={patch} />
        <Card title="Reporting period">
          <Field label="Show months as" hint="Changing this only changes reports — your records stay the same.">
            <Select value={d?.reporting_period ?? "calendar"} onChange={(e) => patch({ reporting_period: e.target.value })}>
              <option value="calendar">Calendar month (1st – last day)</option>
              <option value="salary_cycle" disabled={!sources.data?.some((x) => x.payday_day)}>
                Salary to salary {sources.data?.some((x) => x.payday_day) ? "" : "(set a payday first)"}
              </option>
            </Select>
          </Field>
        </Card>
        <Card title="Paydays & worker status">
          {(sources.data ?? []).length === 0 && <p className="text-sm text-muted">Add an income source under Income.</p>}
          {(sources.data ?? []).map((src) => (
            <div key={src.id} className="mb-3 grid grid-cols-[1fr_90px_150px] items-end gap-2">
              <span className="pb-2 text-sm font-medium">{src.name}</span>
              <Field label="Payday">
                <Input inputMode="numeric" defaultValue={src.payday_day ?? ""} placeholder="—" onBlur={(e) => patch({ payday_day: Number(e.target.value || 0) }, `/income-sources/${src.id}`)} />
              </Field>
              <Field label="Lindung 24 Jam">
                <Select value={src.skbbk_participation} onChange={(e) => patch({ skbbk_participation: e.target.value }, `/income-sources/${src.id}`)}>
                  <option value="unknown">Not sure (use payslip)</option>
                  <option value="opted_in">Participating</option>
                  <option value="opted_out">Opted out</option>
                  <option value="mandatory">Mandatory (foreign worker)</option>
                </Select>
              </Field>
            </div>
          ))}
          <p className="text-xs text-muted">Finsight never invents a payday. Lindung 24 Jam is voluntary for Malaysian workers from 8 Jul 2026; your payslip is always the source of truth.</p>
        </Card>
        <Card title="Credit cards">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={!!d?.card_remaining_due_counts_credits} onChange={(e) => patch({ card_remaining_due_counts_credits: e.target.checked })} />
            Refunds after the statement reduce "still to pay"
          </label>
          <p className="mt-1 text-xs text-muted">Off by default (conservative). Banks differ.</p>
        </Card>
        <Card title="Retirement">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={!!d?.epf_tracking_enabled} onChange={(e) => patch({ epf_tracking_enabled: e.target.checked })} />
            Track my full EPF balance (incl. employer contributions)
          </label>
          <p className="mt-1 text-xs text-muted">Your own EPF contributions are always recorded as retirement savings.</p>
        </Card>
        <AiCard d={d} patch={patch} />
        <RulesCard />
        <Card title="Password">
          <p className="text-sm text-muted">
            Your password is changed on the server with <code className="rounded bg-surface-2 px-1">finsight set-password</code>. Changing it signs out every device.
          </p>
        </Card>
      </div>
    </>
  );
}

function AiCard({ d, patch }: { d: any; patch: (b: any) => void }) {
  const imp = useApi<any>("/imports/settings");
  const info = useApi<any>("/settings/ai");
  const u = imp.data?.ai_usage;
  const p = info.data;
  const [models, setModels] = useState<{ id: string; name: string }[] | null>(null);
  const [note, setNote] = useState<{ tone: "brand" | "danger"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function discover() {
    setBusy(true);
    setNote(null);
    try {
      const r = await api<any>("/settings/ai/models");
      setModels(r.models);
      setNote({ tone: "brand", text: `${r.models.length} models found at ${r.endpoint}.` });
    } catch (e) {
      setNote({ tone: "danger", text: (e as ApiError).problem.detail });
    } finally {
      setBusy(false);
    }
  }
  async function test(model: string) {
    setBusy(true);
    setNote(null);
    try {
      const r = await api<any>("/settings/ai/test", { method: "POST", body: { model } });
      setNote(
        r.ok
          ? { tone: "brand", text: `Connected: ${r.model} at ${r.endpoint} replied "${r.reply}" in ${r.latency_ms} ms.` }
          : { tone: "danger", text: `${r.model} at ${r.endpoint} failed: ${r.error}.` },
      );
    } catch (e) {
      setNote({ tone: "danger", text: (e as ApiError).problem.detail });
    } finally {
      setBusy(false);
    }
  }
  async function choose(body: any) {
    await patch(body);
    info.reload();
    imp.reload();
  }
  const ids = models?.map((m) => m.id) ?? [];
  const pick = (key: "ai_chat_model" | "ai_document_model", current?: string) => (
    <Select value={current ?? ""} onChange={(e) => choose({ [key]: e.target.value || null })} aria-label={key}>
      <option value="">Server default</option>
      {current && !ids.includes(current) && <option value={current}>{current}</option>}
      {ids.map((id) => (
        <option key={id} value={id}>{id}</option>
      ))}
    </Select>
  );
  return (
    <Card title="AI">
      <Row label="Server allows AI" value={<Badge tone={d?.ai_available ? "brand" : "neutral"}>{d?.ai_available ? "Yes" : "No"}</Badge>} />
      {p && <Row label="Endpoint" value={`${p.endpoint}${p.custom_endpoint ? " (custom, Anthropic-compatible)" : ""}`} />}
      {p && <Row label="API key" value={<Badge tone={p.key_configured ? "brand" : "warn"}>{p.key_configured ? "Configured on the server" : "Not configured"}</Badge>} />}
      {p && !p.key_configured && (
        <p className="mt-1 text-xs text-muted">Add FINSIGHT_AI_ENABLED, FINSIGHT_ANTHROPIC_API_KEY (and optionally FINSIGHT_AI_BASE_URL) to the server&apos;s .env, then restart. The key is never shown here.</p>
      )}
      <label className="mt-2 flex items-center gap-2 text-sm">
        <input type="checkbox" disabled={!d?.ai_available} checked={!!d?.ai_enabled} onChange={(e) => patch({ ai_enabled: e.target.checked })} />
        Use AI (off = nothing ever leaves this server)
      </label>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button type="button" disabled={busy || !d?.ai_available} onClick={discover}>Discover models</Button>
        <Button type="button" disabled={busy || !d?.ai_available || !p} onClick={() => test(p.chat_model)}>Test chat model</Button>
        <Button type="button" disabled={busy || !d?.ai_available || !p} onClick={() => test(p.document_model)}>Test document model</Button>
      </div>
      {note && <div className="mt-2"><Alert tone={note.tone}>{note.text}</Alert></div>}
      <p className="mt-1 text-xs text-muted">Discovery and tests send only a fixed one-word prompt — never your financial data.</p>
      {p && (
        <>
          <Field label={`Chat model (Ask, assistant) — now ${p.chat_model}`}>{pick("ai_chat_model", p.chat_model_is_default ? undefined : p.chat_model)}</Field>
          <Field label={`Document model (reading statements) — now ${p.document_model}`}>{pick("ai_document_model", p.document_model_is_default ? undefined : p.document_model)}</Field>
          <Field label="Default way to read uploaded statements">
            <Select value={p.document_reading ?? "local"} onChange={(e) => choose({ document_reading: e.target.value })}>
              <option value="local">On this machine (parser / OCR)</option>
              <option value="ai">Read with AI (no OCR)</option>
              <option value="ai_ocr">AI + OCR cross-check</option>
            </Select>
          </Field>
          <p className="mt-1 text-xs text-muted">You can still choose per upload. AI results are always checked and reviewed before anything is posted.</p>
        </>
      )}
      <Field label="Unknown layouts">
        <Select value={d?.unknown_layout_ai ?? "ask"} onChange={(e) => patch({ unknown_layout_ai: e.target.value })}>
          <option value="ask">Ask me each time</option>
          <option value="auto">Send automatically</option>
        </Select>
      </Field>
      <p className="mt-1 text-xs text-muted">A known bank layout that stops reading cleanly is never sent without your approval for that document.</p>
      <Field label="Monthly limit (tokens)">
        <Input inputMode="numeric" defaultValue={d?.ai_monthly_token_cap ?? ""} onBlur={(e) => patch({ ai_monthly_token_cap: Number(e.target.value || 0) })} />
      </Field>
      {u && <Row label="Model" value={u.model} />}
      {u && (
        <Row label="Used this month" value={`${u.tokens.toLocaleString()} of ${u.cap.toLocaleString()} tokens${u.cost_usd ? ` · ≈ USD ${Number(u.cost_usd).toFixed(2)}` : ""}`} />
      )}
      {u && !u.cost_usd && <p className="text-xs text-muted">Cost isn&apos;t shown until prices are configured on the server (never guessed).</p>}
    </Card>
  );
}

function RulesCard() {
  const rules = useApi<any[]>("/statutory/rules");
  return (
    <Card title="Statutory rules (EPF, SOCSO, EIS, Lindung 24 Jam, tax)">
      <p className="mb-2 text-xs text-muted">Only figures from official sources are used. Anything not loaded is never guessed — your payslip&apos;s own figures are used instead.</p>
      <ul className="space-y-1.5 text-sm">
        {(rules.data ?? []).map((r) => (
          <li key={`${r.code}-${r.effective_from}`} className="flex flex-wrap items-start gap-2">
            <Badge tone={r.status === "loaded" ? "brand" : "warn"}>{r.status === "loaded" ? "Loaded" : "Not loaded"}</Badge>
            <span className="flex-1">
              <span className="font-medium">{r.code}</span> · from {r.effective_from}
              {r.effective_to ? ` to ${r.effective_to}` : ""} — {r.note}{" "}
              <a className="text-brand" href={r.source_url} target="_blank" rel="noreferrer noopener">
                source
              </a>{" "}
              <span className="text-muted">(reviewed {r.reviewed_on})</span>
            </span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function BufferCard({ d, patch }: { d: any; patch: (b: any) => void }) {
  const [v, setV] = useState<string | null>(null);
  const current = d?.forecast_buffer ?? "500.00";
  return (
    <Card title="Cash buffer">
      <Field label="Minimum cash you want to keep (RM)" hint="Safe-to-spend and the forecast keep this aside. RM0 is allowed if you choose it.">
        <div className="flex gap-2">
          <Input aria-label="Cash buffer" inputMode="decimal" value={v ?? current} onChange={(e) => setV(e.target.value)} />
          <Button disabled={v === null || v === current} onClick={() => { patch({ forecast_buffer: v }); setV(null); }}>
            Save
          </Button>
        </div>
      </Field>
    </Card>
  );
}

