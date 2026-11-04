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
  const u = imp.data?.ai_usage;
  return (
    <Card title="AI (Claude) for documents Finsight can't read itself">
      <Row label="Server allows AI" value={<Badge tone={d?.ai_available ? "brand" : "neutral"}>{d?.ai_available ? "Yes" : "No"}</Badge>} />
      <label className="mt-2 flex items-center gap-2 text-sm">
        <input type="checkbox" disabled={!d?.ai_available} checked={!!d?.ai_enabled} onChange={(e) => patch({ ai_enabled: e.target.checked })} />
        Use AI as a last resort (off = no document ever leaves this server)
      </label>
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

