"use client";

import { Check } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { AccountForm } from "@/components/account-form";
import { useAccounts } from "@/components/pickers";
import { Alert, Button, Card, Field, Input, Money, MoneyInput, PageHeader, Select } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";
import { KIND_LABEL, monthISO, todayISO } from "@/lib/format";

const STEPS = [
  ["accounts", "Bank & eWallet accounts", "Add where your money lives — Maybank, Touch 'n Go…"],
  ["cards", "Credit cards", "Add your cards and what you owe today."],
  ["salary", "Your salary", "Who pays you and into which account."],
  ["first_salary", "First salary", "What you received this month (payslip optional)."],
] as const;

export default function Setup() {
  const router = useRouter();
  const ob = useApi<any>("/onboarding");
  const [step, setStep] = useState(0);
  const accounts = useAccounts();
  const sources = useApi<any[]>("/income-sources");
  const key = STEPS[step]?.[0];

  async function mark(status: "done" | "skipped") {
    await api(`/onboarding/${key}`, { method: "PUT", body: { status } });
    ob.reload();
    if (step + 1 < STEPS.length) setStep(step + 1);
    else {
      await api("/onboarding/done", { method: "PUT", body: { status: "done" } });
      router.push("/");
    }
  }

  const statusOf = (k: string) => ob.data?.steps.find((s: any) => s.step === k)?.status;
  const list = (kinds: string[]) => (accounts.data ?? []).filter((a) => kinds.includes(a.kind));

  return (
    <>
      <PageHeader title="Set up Finsight" subtitle="Every step is optional. You can come back anytime." />
      <ol className="mb-6 grid gap-2 sm:grid-cols-4">
        {STEPS.map(([k, label], i) => (
          <li key={k}>
            <button onClick={() => setStep(i)} className={`flex w-full items-center gap-2 rounded-lg border px-3 py-2 text-left text-sm ${i === step ? "border-brand bg-brand-soft/40" : "border-line bg-surface"}`}>
              <span className={`grid h-6 w-6 place-items-center rounded-full text-xs font-bold ${statusOf(k) === "done" ? "bg-brand text-white" : "bg-surface-2"}`}>
                {statusOf(k) === "done" ? <Check size={14} /> : i + 1}
              </span>
              {label}
            </button>
          </li>
        ))}
      </ol>

      <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
        <Card title={STEPS[step][1]}>
          <p className="mb-4 text-sm text-muted">{STEPS[step][2]}</p>
          {(key === "accounts" || key === "cards") && (
            <AccountForm key={key} defaultKind={key === "cards" ? "credit_card" : "bank"} onDone={() => accounts.reload()} />
          )}
          {key === "salary" && <SalarySource accounts={accounts.data} onDone={() => sources.reload()} />}
          {key === "first_salary" && (sources.data?.length ? <FirstSalary sources={sources.data} accounts={accounts.data} /> : <Alert tone="info">Add a salary source first (previous step), or skip.</Alert>)}
          <div className="mt-6 flex justify-between gap-2 border-t border-line pt-4">
            <Button variant="ghost" onClick={() => mark("skipped")}>
              Skip for now
            </Button>
            <Button onClick={() => mark("done")}>{step + 1 < STEPS.length ? "Next" : "Finish"}</Button>
          </div>
        </Card>
        <Card title="Added so far">
          {(accounts.data ?? []).length === 0 && <p className="text-sm text-muted">Nothing yet.</p>}
          <ul className="space-y-1 text-sm">
            {(accounts.data ?? []).map((a) => (
              <li key={a.id} className="flex justify-between">
                <span>
                  {a.nickname} <span className="text-xs text-muted">{KIND_LABEL[a.kind]}</span>
                </span>
                <Money value={a.balance} />
              </li>
            ))}
            {(sources.data ?? []).map((s) => (
              <li key={s.id} className="text-muted">
                Salary: {s.name}
              </li>
            ))}
          </ul>
          {list(["bank", "ewallet", "cash"]).length > 0 && (
            <Link href="/" className="mt-4 block text-sm font-semibold text-brand">
              Go to dashboard →
            </Link>
          )}
        </Card>
      </div>
    </>
  );
}

function SalarySource({ accounts, onDone }: { accounts: any; onDone: () => void }) {
  const [f, setF] = useState<any>({ name: "Salary", employer: "", worker_status: "local" });
  const [msg, setMsg] = useState<string | null>(null);
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Employer">
          <Input value={f.employer} onChange={(e) => setF({ ...f, employer: e.target.value, name: e.target.value ? `${e.target.value} salary` : "Salary" })} />
        </Field>
        <Field label="Paid into">
          <Select value={f.deposit_account_id || ""} onChange={(e) => setF({ ...f, deposit_account_id: e.target.value })}>
            <option value="">Choose account</option>
            {(accounts ?? [])
              .filter((a: any) => a.is_liquid)
              .map((a: any) => (
                <option key={a.id} value={a.id}>
                  {a.nickname}
                </option>
              ))}
          </Select>
        </Field>
        <Field label="Payday (optional)" hint="Day of month — we never guess it">
          <Input inputMode="numeric" value={f.payday_day || ""} onChange={(e) => setF({ ...f, payday_day: e.target.value.replace(/\D/g, "") })} />
        </Field>
        <Field label="You are a">
          <Select value={f.worker_status} onChange={(e) => setF({ ...f, worker_status: e.target.value })}>
            <option value="local">Malaysian / local worker</option>
            <option value="foreign">Foreign worker</option>
          </Select>
        </Field>
      </div>
      {msg && <Alert tone="brand">{msg}</Alert>}
      <Button
        variant="secondary"
        onClick={async () => {
          try {
            await api("/income-sources", { method: "POST", body: { ...f, employer: f.employer || undefined, deposit_account_id: f.deposit_account_id || undefined, payday_day: f.payday_day ? Number(f.payday_day) : undefined } });
            setMsg("Salary source added.");
            onDone();
          } catch (e) {
            setMsg((e as ApiError).problem.detail);
          }
        }}
      >
        Add salary source
      </Button>
    </div>
  );
}

function FirstSalary({ sources, accounts }: { sources: any[]; accounts: any }) {
  const [f, setF] = useState<any>({ source: sources[0].id, month: monthISO(), amount: "", date: todayISO(), account: sources[0].deposit_account_id || "" });
  const [msg, setMsg] = useState<{ tone: "brand" | "danger"; text: string } | null>(null);
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Amount received">
          <MoneyInput value={f.amount} onChange={(v) => setF({ ...f, amount: v })} />
        </Field>
        <Field label="Received on">
          <Input type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} />
        </Field>
        <Field label="Into">
          <Select value={f.account} onChange={(e) => setF({ ...f, account: e.target.value })}>
            <option value="">Choose account</option>
            {(accounts ?? [])
              .filter((a: any) => a.is_liquid)
              .map((a: any) => (
                <option key={a.id} value={a.id}>
                  {a.nickname}
                </option>
              ))}
          </Select>
        </Field>
      </div>
      <p className="text-xs text-muted">You can add the payslip breakdown (EPF, SOCSO, PCB…) later under Income — your bank balance won't change.</p>
      {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}
      <Button
        variant="secondary"
        onClick={async () => {
          const [y, m] = f.month.split("-").map(Number);
          const last = new Date(y, m, 0).getDate();
          try {
            await api("/income-records", {
              method: "POST",
              body: { income_source_id: f.source, pay_period_start: `${f.month}-01`, pay_period_end: `${f.month}-${last}`, deposit: { account_id: f.account, date: f.date, amount: f.amount } },
            });
            setMsg({ tone: "brand", text: "Salary recorded." });
          } catch (e) {
            setMsg({ tone: "danger", text: (e as ApiError).problem.detail });
          }
        }}
      >
        Record salary
      </Button>
    </div>
  );
}
