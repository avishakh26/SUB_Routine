"use client";

import { useState } from "react";
import { Loader2 } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export default function LoginPage() {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="relative flex min-h-screen flex-col overflow-hidden">
      <svg aria-hidden className="pointer-events-none absolute inset-0 -z-10 h-full w-full" viewBox="0 0 1200 900" preserveAspectRatio="xMidYMid slice" fill="none" strokeLinecap="round">
        <path d="M-40 640C90 560 150 470 190 380" stroke="#6d28d9" strokeWidth="34" opacity="0.55" />
        <path d="M1240 300C1090 330 960 470 1010 520s150-90 90-150" stroke="#2b1f7a" strokeWidth="30" opacity="0.6" />
      </svg>

      <div className="flex flex-1 flex-col items-center justify-center gap-10 px-6 py-12 lg:flex-row lg:gap-20">
        <section className="max-w-xl space-y-6 text-center lg:text-left">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/stamford-logo.svg" alt="Stamford University Bangladesh" width={731} height={282} className="mx-auto w-44 rounded-xl lg:mx-0" />
          <h1 className="text-4xl leading-[1.1] font-medium tracking-tight md:text-6xl">
            Build the routine <span className="text-gradient font-semibold">without the clashes</span>
          </h1>
          <p className="text-lg text-muted-foreground">AI-powered academic scheduling: every batch, teacher and room checked before you publish.</p>
        </section>

        <Card className="w-full max-w-sm bg-card/70 py-8 backdrop-blur-xl [--card-spacing:--spacing(7)]">
          <CardHeader>
            <CardTitle className="text-2xl">Routine Committee</CardTitle>
            <CardDescription>Sign in to continue</CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={submit} className="space-y-4">
              <div className="space-y-1.5">
                <Label htmlFor="email">Email</Label>
                <Input id="email" type="email" autoComplete="username" className="h-11 rounded-full px-4" value={email} onChange={(e) => setEmail(e.target.value)} required />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="password">Password</Label>
                <Input id="password" type="password" autoComplete="current-password" className="h-11 rounded-full px-4" value={password} onChange={(e) => setPassword(e.target.value)} required />
              </div>
              {error && <p className="text-sm text-destructive">{error}</p>}
              <Button type="submit" className="h-11 w-full text-base" disabled={busy}>
                {busy && <Loader2 className="animate-spin" />} Sign in
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>

      <div aria-hidden className="-mx-4 mb-6 -rotate-2 overflow-hidden bg-[#b7a4ff] py-3 text-sm font-medium tracking-wide text-[#14082e] uppercase">
        <div className="ribbon flex w-max">
          {[0, 1].map((copy) => (
            <div key={copy} className="flex">
              {["Conflict-free timetables", "Room and lab allocation", "Faculty preferences", "AI assistant", "PDF and Excel export"].map((t) => (
                <span key={t} className="flex items-center gap-8 pr-8 whitespace-nowrap">
                  {t} <span>✦</span>
                </span>
              ))}
            </div>
          ))}
        </div>
      </div>
    </main>
  );
}
