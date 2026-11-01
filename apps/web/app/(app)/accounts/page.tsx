"use client";

import Link from "next/link";
import { useState } from "react";
import { AccountForm } from "@/components/account-form";
import { useAccounts } from "@/components/pickers";
import { Button, Card, Empty, Modal, Money, PageHeader } from "@/components/ui";
import { isZero, KIND_LABEL, shortDate } from "@/lib/format";

const GROUPS = [
  ["Bank", ["bank"]],
  ["eWallets & cash", ["ewallet", "cash"]],
  ["Credit cards", ["credit_card"]],
  ["Loans & financing", ["loan", "bnpl"]],
  ["Other", ["investment", "property", "other"]],
] as const;

export default function Accounts() {
  const { data, reload } = useAccounts();
  const [open, setOpen] = useState(false);
  return (
    <>
      <PageHeader title="Accounts" subtitle="Your bank accounts, eWallets, cards and loans." action={<Button onClick={() => setOpen(true)}>Add account</Button>} />
      {data && data.length === 0 && <Empty title="No accounts yet" action={<Button onClick={() => setOpen(true)}>Add your first account</Button>}>Start with your main bank account and Touch 'n Go.</Empty>}
      <div className="grid gap-4 md:grid-cols-2">
        {GROUPS.map(([title, kinds]) => {
          const list = (data ?? []).filter((a) => (kinds as readonly string[]).includes(a.kind));
          if (!list.length) return null;
          return (
            <Card key={title} title={title}>
              <ul className="divide-y divide-line">
                {list.map((a) => (
                  <li key={a.id}>
                    <Link href={`/accounts/${a.id}`} className="flex items-center justify-between py-2.5 hover:opacity-80">
                      <div>
                        <p className="font-medium">{a.nickname}</p>
                        <p className="text-xs text-muted">
                          {KIND_LABEL[a.kind]}
                          {a.masked_number ? ` ••${a.masked_number}` : ""}
                          {a.spendable_balance && !isZero((a as any).set_aside) ? " · some money set aside" : ""}
                        </p>
                        {(a as any).data && (
                          <p className={`text-xs ${(a as any).data.level === "current" ? "text-muted" : "text-warn"}`}>
                            {(a as any).data.verified_as_of ? `Statement-verified to ${shortDate((a as any).data.verified_as_of)}` : "Not statement-verified"}
                            {" · "}
                            {(a as any).data.freshness}
                            {(a as any).data.missing_periods?.length ? ` · ${(a as any).data.missing_periods.length} missing period(s)` : ""}
                          </p>
                        )}
                      </div>
                      <div className="text-right">
                        <Money value={a.balance} className="font-semibold" />
                        <p className="text-xs text-muted">{["credit_card", "loan", "bnpl"].includes(a.kind) ? "owed" : a.spendable_balance && !isZero((a as any).set_aside) ? <>spendable <Money value={a.spendable_balance} /></> : "balance"}</p>
                      </div>
                    </Link>
                  </li>
                ))}
              </ul>
            </Card>
          );
        })}
      </div>
      <Modal open={open} onClose={() => setOpen(false)} title="Add account">
        <AccountForm
          onDone={() => {
            setOpen(false);
            reload();
          }}
        />
      </Modal>
    </>
  );
}
