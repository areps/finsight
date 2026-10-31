"use client";

import clsx from "clsx";
import { X } from "lucide-react";
import { ReactNode, useEffect, useRef } from "react";
import { isNegative, rm } from "@/lib/format";

export function Logo({ className, mark = false }: { className?: string; mark?: boolean }) {
  // Text wordmark mirrors the official logo: "Fin" in ink, "sight" in the green gradient, 3-bar mark in the "g".
  if (mark) {
    return (
      <svg viewBox="0 0 32 32" className={className} aria-label="Finsight">
        <defs>
          <linearGradient id="fs-g" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#168663" />
            <stop offset="1" stopColor="#0E7053" />
          </linearGradient>
        </defs>
        <rect width="32" height="32" rx="8" fill="url(#fs-g)" />
        <rect x="9" y="17" width="3.5" height="7" rx="1" fill="#fff" />
        <rect x="14.25" y="13" width="3.5" height="11" rx="1" fill="#fff" />
        <rect x="19.5" y="8" width="3.5" height="16" rx="1" fill="#fff" />
      </svg>
    );
  }
  return (
    <span className={clsx("inline-flex items-baseline font-extrabold tracking-tight select-none", className)} aria-label="Finsight">
      <span className="text-ink">Fin</span>
      <span className="bg-gradient-to-br from-[#168663] to-[#0E7053] bg-clip-text text-transparent dark:from-[#2fb488] dark:to-[#25a07a]">
        sight
      </span>
    </span>
  );
}

type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "ghost" | "danger"; size?: "sm" | "md" };
export function Button({ variant = "primary", size = "md", className, ...p }: BtnProps) {
  return (
    <button
      {...p}
      className={clsx(
        "inline-flex items-center justify-center gap-2 rounded-lg font-semibold transition-colors disabled:opacity-50 disabled:pointer-events-none",
        size === "sm" ? "h-8 px-3 text-sm" : "h-10 px-4 text-sm",
        variant === "primary" && "bg-brand text-white hover:bg-brand-strong",
        variant === "secondary" && "border border-line bg-surface hover:bg-surface-2",
        variant === "ghost" && "hover:bg-surface-2 text-ink",
        variant === "danger" && "bg-danger text-white hover:opacity-90",
        className,
      )}
    />
  );
}

export function Card({ children, className, title, action }: { children: ReactNode; className?: string; title?: ReactNode; action?: ReactNode }) {
  return (
    <section className={clsx("rounded-xl border border-line bg-surface p-4 sm:p-5", className)}>
      {(title || action) && (
        <div className="mb-3 flex items-center justify-between gap-3">
          {title && <h2 className="text-sm font-semibold text-muted">{title}</h2>}
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

export function Money({ value, className, sign }: { value: string | null | undefined; className?: string; sign?: boolean }) {
  return <span className={clsx("num", isNegative(value) && "text-danger", className)}>{rm(value, { sign })}</span>;
}

export function Stat({ label, value, hint, tone, badge }: { label: string; value: string | null | undefined; hint?: ReactNode; tone?: "brand" | "warn"; badge?: ReactNode }) {
  return (
    <div className="rounded-xl border border-line bg-surface p-4">
      <div className="flex items-center justify-between gap-2">
        <div className="text-xs font-medium text-muted">{label}</div>
        {badge}
      </div>
      <div className={clsx("mt-1 text-2xl font-bold num", tone === "brand" && "text-brand")}>
        <Money value={value} />
      </div>
      {hint && <div className="mt-1 text-xs text-muted">{hint}</div>}
    </div>
  );
}

export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "brand" | "warn" | "danger" | "info" }) {
  return (
    <span
      className={clsx(
        "inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide",
        tone === "neutral" && "bg-surface-2 text-muted",
        tone === "brand" && "bg-brand-soft text-brand",
        tone === "warn" && "bg-warn-soft text-warn",
        tone === "danger" && "bg-danger-soft text-danger",
        tone === "info" && "bg-info-soft text-info",
      )}
    >
      {children}
    </span>
  );
}

export function Field({ label, children, hint, error }: { label: string; children: ReactNode; hint?: string; error?: string }) {
  return (
    <div>
      <label className="block">
        <span className="mb-1 block text-sm font-medium">{label}</span>
        {children}
      </label>
      {hint && !error && <span className="mt-1 block text-xs text-muted">{hint}</span>}
      {error && <span className="mt-1 block text-xs text-danger">{error}</span>}
    </div>
  );
}

const inputCls = "h-10 w-full rounded-lg border border-line bg-surface px-3 text-sm outline-none focus:border-brand";
export function Input(p: React.InputHTMLAttributes<HTMLInputElement>) {
  return <input {...p} className={clsx(inputCls, p.className)} />;
}
export function MoneyInput({ value, onChange, ...p }: { value: string; onChange: (v: string) => void } & Omit<React.InputHTMLAttributes<HTMLInputElement>, "value" | "onChange">) {
  return (
    <div className="relative">
      <span aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-sm text-muted">RM</span>
      <input
        {...p}
        inputMode="decimal"
        value={value}
        onChange={(e) => onChange(e.target.value.replace(/[^0-9.]/g, ""))}
        className={clsx(inputCls, "pl-10 num")}
        placeholder="0.00"
      />
    </div>
  );
}
export function Select({ children, ...p }: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select {...p} className={clsx(inputCls, p.className)}>
      {children}
    </select>
  );
}

export function Alert({ children, tone = "info" }: { children: ReactNode; tone?: "info" | "warn" | "danger" | "brand" }) {
  return (
    <div
      className={clsx(
        "rounded-lg px-3 py-2 text-sm",
        tone === "info" && "bg-info-soft text-info",
        tone === "warn" && "bg-warn-soft text-warn",
        tone === "danger" && "bg-danger-soft text-danger",
        tone === "brand" && "bg-brand-soft text-brand",
      )}
      role={tone === "danger" ? "alert" : undefined}
    >
      {children}
    </div>
  );
}

export function Modal({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      className={clsx("m-auto w-[calc(100%-2rem)] rounded-2xl border border-line bg-surface p-0 text-ink backdrop:bg-black/40", wide ? "max-w-2xl" : "max-w-lg")}
    >
      <div className="flex items-center justify-between border-b border-line px-5 py-3">
        <h2 className="text-base font-semibold">{title}</h2>
        <button aria-label="Close" onClick={onClose} className="rounded-md p-1 hover:bg-surface-2">
          <X size={18} />
        </button>
      </div>
      <div className="max-h-[75vh] overflow-y-auto px-5 py-4">{open && children}</div>
    </dialog>
  );
}

export function PageHeader({ title, subtitle, action }: { title: string; subtitle?: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-muted">{subtitle}</p>}
      </div>
      {action}
    </div>
  );
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="rounded-xl border border-dashed border-line bg-surface px-5 py-10 text-center">
      <p className="font-semibold">{title}</p>
      {children && <p className="mx-auto mt-1 max-w-md text-sm text-muted">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Row({ label, value, strong }: { label: ReactNode; value: ReactNode; strong?: boolean }) {
  return (
    <div className={clsx("flex items-center justify-between gap-3 py-1.5 text-sm", strong && "font-semibold")}>
      <span className="text-muted">{label}</span>
      <span className="num text-right">{value}</span>
    </div>
  );
}
