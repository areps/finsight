"use client";

import { useState } from "react";
import { AccountSelect, useAccounts } from "@/components/pickers";
import { Alert, Badge, Button, Card, Empty, Field, Input, Modal, Money, MoneyInput, PageHeader, Row, Select } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";
import { shortDate, todayISO } from "@/lib/format";

const KIND: Record<string, string> = {
  epp: "EPP (easy payment plan)",
  ipp: "IPP (Islamic instalment)",
  bt: "Balance transfer",
  cash: "Cash instalment",
  abc: "ABC (balance conversion)",
};

export default function Instalments() {
  const plans = useApi<any[]>("/instalments");
  const accounts = useAccounts();
  const [open, setOpen] = useState(false);
  const [detect, setDetect] = useState(false);
  return (
    <>
      <PageHeader
        title="Instalment plans"
        subtitle="Card purchases and balances turned into monthly instalments. The purchase is counted once — instalments are never new spending."
        action={
          <div className="flex gap-2">
            <Button variant="secondary" onClick={() => setDetect(true)}>
              Find in a statement
            </Button>
            <Button onClick={() => setOpen(true)}>Add a plan</Button>
          </div>
        }
      />
      {plans.data && plans.data.length === 0 && <Empty title="No instalment plans">Add an EPP, IPP, balance transfer, cash instalment or ABC conversion.</Empty>}
      <div className="grid gap-4 lg:grid-cols-2">
        {(plans.data ?? []).map((p) => (
          <Card key={p.id} title={<span className="text-base text-ink">{p.label}</span>} action={<Badge tone="info">{p.kind.toUpperCase()}</Badge>}>
            <Row label="Card" value={p.card} />
            {p.merchant && <Row label="Merchant" value={p.merchant} />}
            <Row label="Principal" value={<Money value={p.principal} />} />
            <Row label={`Monthly instalment × ${p.tenure}`} value={<Money value={p.monthly_instalment} />} />
            <Row label="Billed so far" value={`${p.billed_count} of ${p.tenure} (${p.billed_principal ? "RM" + p.billed_principal : "RM0.00"} principal)`} />
            <Row label="Not yet billed (principal)" value={<Money value={p.unbilled_principal} />} />
            <Row label="Interest and fees (total cost)" value={<Money value={p.total_cost} />} />
            <Row label="Next instalment" value={shortDate(p.next_due_date)} />
            <Row label="Finishes" value={shortDate(p.completion_date)} />
            <p className="mt-2 text-xs text-muted">{p.treatment}</p>
            {!p.purchase_linked && (p.kind === "epp" || p.kind === "ipp") && <p className="mt-1 text-xs text-warn">The original purchase isn't linked to this plan.</p>}
            {!p.terms_confirmed && <Badge tone="warn">Terms to confirm</Badge>}
            <p className="mt-2 text-xs text-muted">Unbilled principal is shown for information. It is not added to what you owe on a statement.</p>
          </Card>
        ))}
      </div>
      <Modal open={open} onClose={() => setOpen(false)} title="Add an instalment plan" wide>
        <PlanForm
          accounts={accounts.data}
          onDone={() => {
            setOpen(false);
            plans.reload();
          }}
        />
      </Modal>
      <Modal open={detect} onClose={() => setDetect(false)} title="Plans found on a statement" wide>
        <DetectForm
          onDone={() => {
            setDetect(false);
            plans.reload();
          }}
        />
      </Modal>
    </>
  );
}

function PlanForm({ accounts, onDone }: { accounts: any; onDone: () => void }) {
  const [f, setF] = useState<any>({ kind: "epp", label: "", principal: "", tenure: "12", conversion_date: todayISO(), first_billing_date: todayISO(), interest_total: "", fee_total: "", upfront_fee: "", record: true });
  const [err, setErr] = useState<string | null>(null);
  async function save() {
    try {
      const body: any = {
        kind: f.kind,
        card_id: f.card_id,
        label: f.label,
        principal: f.principal,
        tenure: Number(f.tenure),
        conversion_date: f.conversion_date,
        first_billing_date: f.first_billing_date,
        merchant: f.merchant || undefined,
        interest_total: f.interest_total || "0.00",
        fee_total: f.fee_total || "0.00",
        upfront_fee: f.upfront_fee || "0.00",
        source_account_id: f.source_account_id || undefined,
      };
      if ((f.kind === "epp" || f.kind === "ipp") && f.record) body.record_purchase = { category_code: f.category_code || undefined, date: f.conversion_date };
      await api("/instalments", { method: "POST", body });
      onDone();
    } catch (e) {
      const p = (e as ApiError).problem;
      setErr(p.errors?.length ? p.errors.map((x) => x.message).join(" · ") : p.detail);
    }
  }
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3">
        <Field label="Plan type">
          <Select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
            {Object.entries(KIND).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Card">
          <AccountSelect accounts={accounts} kinds={["credit_card"]} value={f.card_id || ""} onChange={(v) => setF({ ...f, card_id: v })} />
        </Field>
        <Field label="Name">
          <Input value={f.label} onChange={(e) => setF({ ...f, label: e.target.value })} />
        </Field>
        <Field label="Merchant (optional)">
          <Input value={f.merchant || ""} onChange={(e) => setF({ ...f, merchant: e.target.value })} />
        </Field>
        <Field label="Amount (principal)">
          <MoneyInput value={f.principal} onChange={(v) => setF({ ...f, principal: v })} />
        </Field>
        <Field label="Months">
          <Input inputMode="numeric" value={f.tenure} onChange={(e) => setF({ ...f, tenure: e.target.value.replace(/\D/g, "") })} />
        </Field>
        <Field label="Conversion date">
          <Input type="date" value={f.conversion_date} onChange={(e) => setF({ ...f, conversion_date: e.target.value })} />
        </Field>
        <Field label="First instalment billed">
          <Input type="date" value={f.first_billing_date} onChange={(e) => setF({ ...f, first_billing_date: e.target.value })} />
        </Field>
        <Field label="Total interest (if any)">
          <MoneyInput value={f.interest_total} onChange={(v) => setF({ ...f, interest_total: v })} />
        </Field>
        <Field label="Fees spread over the plan">
          <MoneyInput value={f.fee_total} onChange={(v) => setF({ ...f, fee_total: v })} />
        </Field>
        <Field label="One-off plan fee">
          <MoneyInput value={f.upfront_fee} onChange={(v) => setF({ ...f, upfront_fee: v })} />
        </Field>
        {(f.kind === "bt" || f.kind === "cash") && (
          <Field label={f.kind === "bt" ? "Moved from (other card)" : "Cash paid into"}>
            <AccountSelect accounts={accounts} kinds={f.kind === "bt" ? ["credit_card", "bnpl"] : ["bank", "cash", "ewallet"]} value={f.source_account_id || ""} onChange={(v) => setF({ ...f, source_account_id: v })} />
          </Field>
        )}
      </div>
      {(f.kind === "epp" || f.kind === "ipp") && (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={f.record} onChange={(e) => setF({ ...f, record: e.target.checked })} />
          Record the purchase on the card now (leave off if you already entered it)
        </label>
      )}
      <p className="text-xs text-muted">Interest and fees you enter are kept as financing cost, separate from the principal.</p>
      {err && <Alert tone="danger">{err}</Alert>}
      <Button className="w-full" onClick={save}>
        Save plan
      </Button>
    </div>
  );
}

function DetectForm({ onDone }: { onDone: () => void }) {
  const [sid, setSid] = useState("");
  const [found, setFound] = useState<any[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [terms, setTerms] = useState<Record<string, any>>({});
  async function look() {
    try {
      setErr(null);
      setFound(await api(`/instalments/detect?statement_id=${encodeURIComponent(sid.trim())}`));
    } catch (e) {
      setErr((e as ApiError).problem.detail);
    }
  }
  async function confirm(c: any) {
    const t = terms[c.statement_line_id] || {};
    try {
      await api("/instalments/detect/confirm", {
        method: "POST",
        body: {
          card_id: c.card_id,
          kind: t.kind || "epp",
          label: c.label,
          instalment_no: c.instalment_no,
          tenure: c.tenure,
          billing_date: c.billing_date,
          principal: t.principal || c.estimated_principal,
          interest_total: t.interest || "0.00",
        },
      });
      onDone();
    } catch (e) {
      setErr((e as ApiError).problem.detail);
    }
  }
  return (
    <div className="space-y-3">
      <Field label="Statement ID" hint="From the statement's address on the Statements & imports page.">
        <Input value={sid} onChange={(e) => setSid(e.target.value)} />
      </Field>
      <Button variant="secondary" onClick={look}>
        Look for plans
      </Button>
      {err && <Alert tone="danger">{err}</Alert>}
      {found && found.length === 0 && <Alert tone="info">No instalment rows with a counter such as “03/12” were found.</Alert>}
      {(found ?? []).map((c) => (
        <div key={c.statement_line_id} className="rounded-lg border border-line p-3 text-sm">
          <p className="font-semibold">
            {c.label} — {c.instalment_no} of {c.tenure}, <Money value={c.monthly_amount} /> a month
          </p>
          <p className="text-xs text-muted">The statement doesn't show the original amount or the interest. Confirm the real terms before saving.</p>
          {c.already_tracked ? (
            <Badge tone="brand">Already tracked</Badge>
          ) : (
            <div className="mt-2 grid grid-cols-3 gap-2">
              <Select value={terms[c.statement_line_id]?.kind || "epp"} onChange={(e) => setTerms({ ...terms, [c.statement_line_id]: { ...terms[c.statement_line_id], kind: e.target.value } })}>
                <option value="epp">EPP</option>
                <option value="ipp">IPP</option>
                <option value="bt">Balance transfer</option>
                <option value="abc">ABC</option>
              </Select>
              <MoneyInput value={terms[c.statement_line_id]?.principal ?? c.estimated_principal} onChange={(v) => setTerms({ ...terms, [c.statement_line_id]: { ...terms[c.statement_line_id], principal: v } })} />
              <Button size="sm" onClick={() => confirm(c)}>
                Confirm terms
              </Button>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
