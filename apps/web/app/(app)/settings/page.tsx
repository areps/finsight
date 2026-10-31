"use client";

import { useState } from "react";
import { Alert, Badge, Card, Field, Input, PageHeader, Row, Select } from "@/components/ui";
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
        <Card title="AI features">
          <Row label="Status" value={<Badge>Off</Badge>} />
          <p className="text-xs text-muted">Statement reading and AI insights arrive in later phases. Finsight works fully without AI.</p>
        </Card>
        <Card title="Password">
          <p className="text-sm text-muted">
            Your password is changed on the server with <code className="rounded bg-surface-2 px-1">finsight set-password</code>. Changing it signs out every device.
          </p>
        </Card>
      </div>
    </>
  );
}
