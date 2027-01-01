"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Loader2, Sparkles } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { rememberRoutine } from "@/lib/store";
import type { Batch, GenerateResult, RoutineSummary } from "@/lib/types";
import { ComparisonTable } from "@/components/metrics";
import { DiagnosticsCard } from "@/components/diagnostics";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

type Strategy = { key: string; label: string; description: string };

export default function GeneratePage() {
  const router = useRouter();
  const [batches, setBatches] = useState<Batch[]>([]);
  const [strategies, setStrategies] = useState<Strategy[]>([]);
  const [selBatches, setSelBatches] = useState<number[]>([]);
  const [selStrats, setSelStrats] = useState<string[]>([]);
  const [customLimit, setCustomLimit] = useState<string | null>(null);
  const timeLimit = customLimit ?? (selBatches.length >= 8 ? "20" : "8");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<GenerateResult | null>(null);

  useEffect(() => {
    Promise.all([api<Batch[]>("/batches"), api<Strategy[]>("/strategies")])
      .then(([b, s]) => {
        setBatches(b);
        setSelBatches(b.map((x) => x.id));
        setStrategies(s);
        setSelStrats(s.map((x) => x.key));
      })
      .catch((e) => toast.error(e.message));
  }, []);

  const toggle = <T,>(arr: T[], v: T) => (arr.includes(v) ? arr.filter((x) => x !== v) : [...arr, v]);

  async function generate() {
    setBusy(true);
    setResult(null);
    try {
      const r = await api<GenerateResult>("/routines/generate", { method: "POST", json: { batch_ids: selBatches, strategies: selStrats, time_limit: Number(timeLimit) } });
      setResult(r);
      if (r.feasible) toast.success(`${r.options.length} validated routine option(s) generated`);
      else if (r.diagnostics?.issues.some((issue) => issue.code === "TIMEOUT")) {
        toast.warning("Search timed out. Increase the time per option or select fewer batches.");
      } else toast.error("No valid routine exists — see the diagnosis");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Generation failed");
    } finally {
      setBusy(false);
    }
  }

  function open(o: RoutineSummary) {
    rememberRoutine(o.routine_id);
    router.push("/timetable");
  }

  return (
    <div className="space-y-7">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Generate &amp; Compare</h1>
        <p className="text-sm text-muted-foreground">
          Choose batches and compare schedules. Each option is checked for class, faculty and room conflicts.
        </p>
      </div>
      <Card>
        <CardHeader>
          <CardTitle>Scope &amp; strategies</CardTitle>
          <CardDescription>Choose what to prioritise. Every strategy follows the same scheduling rules.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-7">
          <div>
            <p className="mb-3 text-sm font-medium">Batches <span className="font-normal text-muted-foreground">(student count)</span></p>
            <div className="flex flex-wrap gap-2">
              {batches.map((b) => (
                <button
                  key={b.id}
                  disabled={busy}
                  aria-pressed={selBatches.includes(b.id)}
                  onClick={() => setSelBatches((s) => toggle(s, b.id))}
                  className={`min-h-11 rounded-full border px-4 py-2 text-sm font-medium transition-colors hover:border-primary ${selBatches.includes(b.id) ? "border-primary bg-primary text-primary-foreground" : "bg-background"}`}
                >
                  {b.code} <span className="opacity-90">({b.student_count})</span>
                </button>
              ))}
            </div>
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            {strategies.map((s) => (
              <label key={s.key} className={`flex cursor-pointer gap-3 rounded-xl border p-4 sm:p-5 ${selStrats.includes(s.key) ? "border-primary bg-accent" : ""}`}>
                <input disabled={busy} type="checkbox" className="mt-0.5 size-5 shrink-0" checked={selStrats.includes(s.key)} onChange={() => setSelStrats((x) => toggle(x, s.key))} />
                <span>
                  <span className="block text-sm font-medium">{s.label}</span>
                  <span className="mt-1 block text-sm leading-relaxed text-muted-foreground">{s.description}</span>
                </span>
              </label>
            ))}
          </div>
          <div className="flex flex-wrap items-end gap-4">
            <div className="space-y-2">
              <Label htmlFor="tl">Search time per option (1–120 s)</Label>
              <Input id="tl" disabled={busy} type="number" step="any" min={1} max={120} value={timeLimit} onChange={(e) => setCustomLimit(e.target.value)} className="w-32" />
            </div>
            <Button size="lg" onClick={generate} disabled={busy || !(Number(timeLimit) >= 1 && Number(timeLimit) <= 120) || !selBatches.length || !selStrats.length}>
              {busy ? <Loader2 className="animate-spin" /> : <Sparkles />} {busy ? `Solving… (~${Number(timeLimit) * selStrats.length}s)` : "Generate routines"}
            </Button>
          </div>
        </CardContent>
      </Card>

      {result && !result.feasible && result.diagnostics && <DiagnosticsCard diag={result.diagnostics} />}
      {result && result.options.length > 0 && (
        <div className="space-y-2">
          <h2 className="text-lg font-semibold">Side-by-side comparison</h2>
          <ComparisonTable options={result.options} onOpen={open} />
        </div>
      )}
    </div>
  );
}
