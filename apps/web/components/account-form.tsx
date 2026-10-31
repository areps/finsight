"use client";

import { FormEvent, useState } from "react";
import { api, ApiError, useApi } from "@/lib/api";
import { todayISO } from "@/lib/format";
import { Alert, Button, Field, Input, MoneyInput, Select } from "./ui";

const LOAN_TYPES = [
  ["housing", "Housing loan / home financing"],
  ["asbf", "ASB financing (ASBF)"],
  ["personal", "Personal loan / financing"],
  ["hire_purchase", "Car hire purchase"],
  ["ptptn", "PTPTN"],
  ["non_bank", "Non-bank loan (e.g. SLoan)"],
  ["family", "Family / personal loan"],
];

export function AccountForm({ defaultKind = "bank", onDone }: { defaultKind?: string; onDone: (acc: any) => void }) {
  const [f, setF] = useState<Record<string, any>>({ kind: defaultKind, opening_date: todayISO() });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const inst = useApi<any[]>("/institutions");
  const set = (k: string) => (v: any) => setF((x) => ({ ...x, [k]: v }));
  const k = f.kind;
  const instKinds: Record<string, string[]> = { bank: ["bank"], ewallet: ["ewallet"], credit_card: ["bank"], loan: ["bank", "lender"], bnpl: ["bnpl"] };

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    const body: any = {
      kind: k,
      nickname: f.nickname,
      institution_id: f.institution_id || undefined,
      masked_number: f.masked_number || undefined,
      opening_balance: f.opening_balance || undefined,
      opening_date: f.opening_balance ? f.opening_date : undefined,
    };
    if (k === "credit_card") body.card = { credit_limit: f.credit_limit || undefined, statement_day: f.statement_day ? Number(f.statement_day) : undefined, due_day: f.due_day ? Number(f.due_day) : undefined };
    if (k === "loan") {
      body.loan_type = f.loan_type;
      body.is_islamic = !!f.is_islamic;
    }
    try {
      const acc = await api("/accounts", { method: "POST", body });
      setF({ kind: defaultKind, opening_date: todayISO() }); // never carry values into the next account
      onDone(acc);
    } catch (e2) {
      const p = (e2 as ApiError).problem;
      setErr(p.errors?.length ? p.errors.map((x) => x.message).join(" · ") : p.detail);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      <Field label="Type">
        <Select value={k} onChange={(e) => set("kind")(e.target.value)}>
          <option value="bank">Bank account</option>
          <option value="ewallet">eWallet (TNG, ShopeePay…)</option>
          <option value="cash">Cash</option>
          <option value="credit_card">Credit card</option>
          <option value="loan">Loan / financing</option>
          <option value="property">Property</option>
          <option value="investment">Investment (e.g. ASB)</option>
          <option value="other">Other asset</option>
        </Select>
      </Field>
      {instKinds[k] && (
        <Field label="Bank / provider">
          <Select value={f.institution_id || ""} onChange={(e) => set("institution_id")(e.target.value)}>
            <option value="">Choose (optional)</option>
            {(inst.data ?? [])
              .filter((i) => instKinds[k].includes(i.kind))
              .map((i) => (
                <option key={i.id} value={i.id}>
                  {i.name}
                </option>
              ))}
          </Select>
        </Field>
      )}
      <Field label="Name" hint="What you call it, e.g. Maybank Savings">
        <Input value={f.nickname || ""} onChange={(e) => set("nickname")(e.target.value)} required />
      </Field>
      {["bank", "credit_card", "ewallet"].includes(k) && (
        <Field label="Last 4 digits (optional)" hint="Only the last 4 digits are stored">
          <Input inputMode="numeric" maxLength={4} value={f.masked_number || ""} onChange={(e) => set("masked_number")(e.target.value.replace(/\D/g, ""))} />
        </Field>
      )}
      {k === "loan" && (
        <>
          <Field label="Kind of loan">
            <Select value={f.loan_type || ""} onChange={(e) => set("loan_type")(e.target.value)} required>
              <option value="">Choose</option>
              {LOAN_TYPES.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </Select>
          </Field>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={!!f.is_islamic} onChange={(e) => set("is_islamic")(e.target.checked)} /> Islamic financing (uses "profit" wording)
          </label>
        </>
      )}
      {k === "credit_card" && (
        <div className="grid grid-cols-3 gap-3">
          <Field label="Credit limit">
            <MoneyInput value={f.credit_limit || ""} onChange={set("credit_limit")} />
          </Field>
          <Field label="Statement day">
            <Input inputMode="numeric" value={f.statement_day || ""} onChange={(e) => set("statement_day")(e.target.value.replace(/\D/g, ""))} placeholder="25" />
          </Field>
          <Field label="Due day">
            <Input inputMode="numeric" value={f.due_day || ""} onChange={(e) => set("due_day")(e.target.value.replace(/\D/g, ""))} placeholder="14" />
          </Field>
        </div>
      )}
      <div className="grid grid-cols-2 gap-3">
        <Field label={["credit_card", "loan"].includes(k) ? "Amount owed today" : "Current balance"} hint="Optional — you can add it later">
          <MoneyInput value={f.opening_balance || ""} onChange={set("opening_balance")} />
        </Field>
        <Field label="As of">
          <Input type="date" value={f.opening_date} onChange={(e) => set("opening_date")(e.target.value)} />
        </Field>
      </div>
      {err && <Alert tone="danger">{err}</Alert>}
      <Button type="submit" disabled={busy} className="w-full">
        {busy ? "Saving…" : "Add account"}
      </Button>
    </form>
  );
}
