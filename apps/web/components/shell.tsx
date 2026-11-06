"use client";

import clsx from "clsx";
import {
  ArrowLeftRight,
  BarChart3,
  CalendarClock,
  Waves,
  TrendingUp,
  Target,
  ClipboardList,
  MessageSquareText,
  Sparkles,
  CalendarDays,
  Layers,
  ShoppingBag,
  CreditCard,
  FileUp,
  HandCoins,
  Landmark,
  LayoutDashboard,
  ListOrdered,
  LogOut,
  PiggyBank,
  Plus,
  Settings,
  Users,
  Wallet,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { ReactNode, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Logo } from "./ui";

const NAV = [
  { href: "/", label: "Dashboard", icon: LayoutDashboard },
  { href: "/transactions", label: "Transactions", icon: ListOrdered },
  { href: "/forecast", label: "Forecast", icon: TrendingUp },
  { href: "/budgets", label: "Budgets & goals", icon: Target },
  { href: "/reviews", label: "Reviews", icon: ClipboardList },
  { href: "/spending", label: "Spending", icon: BarChart3 },
  { href: "/cash-flow", label: "Cash flow", icon: Waves },
  { href: "/unmatched", label: "Unmatched money", icon: ArrowLeftRight },
  { href: "/imports", label: "Statements & imports", icon: FileUp },
  { href: "/ask", label: "Ask your money", icon: Sparkles },
  { href: "/assistant", label: "Assistant", icon: MessageSquareText },
  { href: "/accounts", label: "Accounts", icon: Wallet },
  { href: "/income", label: "Income", icon: HandCoins },
  { href: "/cards", label: "Cards", icon: CreditCard },
  { href: "/loans", label: "Loans", icon: Landmark },
  { href: "/instalments", label: "Instalment plans", icon: Layers },
  { href: "/bnpl", label: "Buy now pay later", icon: ShoppingBag },
  { href: "/debt-calendar", label: "Debt calendar", icon: CalendarDays },
  { href: "/set-aside", label: "Money set aside", icon: PiggyBank },
  { href: "/reimbursements", label: "Someone owes me", icon: Users },
  { href: "/commitments", label: "Commitments", icon: CalendarClock },
  { href: "/settings", label: "Settings", icon: Settings },
];
const MOBILE = ["/", "/transactions", "/cards", "/set-aside", "/settings"];

export function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const [ok, setOk] = useState(false);

  useEffect(() => {
    api<{ authenticated: boolean }>("/auth/session")
      .then((s) => (s.authenticated ? setOk(true) : router.replace("/login")))
      .catch(() => router.replace("/login"));
  }, [router]);

  async function logout() {
    await api("/auth/logout", { method: "POST" }).catch(() => undefined);
    router.replace("/login");
  }

  if (!ok) return <div className="grid min-h-dvh place-items-center text-sm text-muted">Loading…</div>;

  const active = (href: string) => (href === "/" ? path === "/" : path.startsWith(href));
  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[240px_1fr]">
      <aside className="sticky top-0 hidden h-dvh flex-col border-r border-line bg-surface px-3 py-5 lg:flex">
        <Link href="/" className="mb-6 px-3 text-2xl">
          <Logo />
        </Link>
        <nav className="-mx-1 flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto px-1">
          {NAV.map(({ href, label, icon: Icon }) => (
            <Link
              key={href}
              href={href}
              className={clsx(
                "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium",
                active(href) ? "bg-brand-soft text-brand" : "text-muted hover:bg-surface-2 hover:text-ink",
              )}
            >
              <Icon size={18} /> {label}
            </Link>
          ))}
        </nav>
        <Link href="/transactions/new" className="mb-2 flex items-center justify-center gap-2 rounded-lg bg-brand px-3 py-2.5 text-sm font-semibold text-white hover:bg-brand-strong">
          <Plus size={18} /> Add transaction
        </Link>
        <button onClick={logout} className="flex items-center gap-3 rounded-lg px-3 py-2 text-sm text-muted hover:bg-surface-2">
          <LogOut size={18} /> Log out
        </button>
      </aside>

      <header className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-surface/90 px-4 py-3 backdrop-blur lg:hidden" style={{ paddingTop: "max(0.75rem, env(safe-area-inset-top))" }}>
        <Link href="/" className="text-xl">
          <Logo />
        </Link>
        <Link href="/transactions/new" aria-label="Add transaction" className="rounded-full bg-brand p-2 text-white">
          <Plus size={18} />
        </Link>
      </header>

      <main className="mx-auto w-full max-w-6xl px-4 pb-28 pt-5 sm:px-6 lg:pb-10 lg:pt-8">{children}</main>

      <nav className="fixed inset-x-0 bottom-0 z-10 grid grid-cols-5 border-t border-line bg-surface lg:hidden" style={{ paddingBottom: "env(safe-area-inset-bottom)" }}>
        {NAV.filter((n) => MOBILE.includes(n.href)).map(({ href, label, icon: Icon }) => (
          <Link key={href} href={href} className={clsx("flex flex-col items-center gap-0.5 py-2 text-[11px]", active(href) ? "text-brand" : "text-muted")}>
            <Icon size={20} />
            {label.split(" ")[0]}
          </Link>
        ))}
      </nav>
    </div>
  );
}
