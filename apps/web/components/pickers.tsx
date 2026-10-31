"use client";

import { useApi } from "@/lib/api";
import { KIND_LABEL } from "@/lib/format";
import { Select } from "./ui";

export type Account = {
  id: string;
  kind: string;
  nickname: string;
  balance: string;
  is_liquid: boolean;
  masked_number?: string | null;
  spendable_balance?: string;
  loan_type?: string | null;
  is_islamic?: boolean;
};

export function useAccounts() {
  return useApi<Account[]>("/accounts");
}

export function AccountSelect({
  accounts,
  kinds,
  value,
  onChange,
  placeholder = "Choose account",
}: {
  accounts: Account[] | null;
  kinds?: string[];
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
}) {
  const list = (accounts ?? []).filter((a) => !kinds || kinds.includes(a.kind));
  return (
    <Select value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{list.length ? placeholder : "No matching accounts — add one first"}</option>
      {list.map((a) => (
        <option key={a.id} value={a.id}>
          {a.nickname} · {KIND_LABEL[a.kind]}
          {a.masked_number ? ` ••${a.masked_number}` : ""}
        </option>
      ))}
    </Select>
  );
}

export function CategorySelect({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const { data } = useApi<{ code: string; name: string }[]>("/categories");
  return (
    <Select value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">Choose category</option>
      {(data ?? []).map((c) => (
        <option key={c.code} value={c.code}>
          {c.name}
        </option>
      ))}
    </Select>
  );
}
