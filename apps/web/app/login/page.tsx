"use client";

import Image from "next/image";
import { useRouter } from "next/navigation";
import { FormEvent, useState } from "react";
import { Alert, Button, Field, Input, Logo } from "@/components/ui";
import { api, ApiError } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/auth/login", { method: "POST", body: { password } });
      router.replace("/");
    } catch (err) {
      const p = (err as ApiError).problem;
      setError(p?.code === "locked_out" ? `Too many attempts. Try again in ${Math.ceil((p.retry_after || 60) / 60)} min.` : p?.detail || "Couldn't log in.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-h-dvh place-items-center px-4">
      <div className="w-full max-w-sm">
        <div className="mb-8 text-center">
          <Image src="/finsight-logo.png" alt="Finsight" width={240} height={80} priority className="mx-auto h-auto w-56 dark:hidden" />
          <div className="hidden text-5xl dark:block">
            <Logo />
          </div>
          <p className="mt-2 text-sm text-muted">Your money, clearly.</p>
        </div>
        <form onSubmit={submit} className="space-y-4 rounded-2xl border border-line bg-surface p-6">
          <Field label="Password">
            <Input type="password" autoFocus autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
          </Field>
          {error && <Alert tone="danger">{error}</Alert>}
          <Button type="submit" disabled={busy || !password} className="w-full">
            {busy ? "Signing in…" : "Sign in"}
          </Button>
          <p className="text-center text-xs text-muted">
            Forgot it? Reset on the server with <code className="rounded bg-surface-2 px-1">finsight set-password</code>.
          </p>
        </form>
      </div>
    </div>
  );
}
