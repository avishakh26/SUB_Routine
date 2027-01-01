"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { CheckCircle2, ExternalLink, GitCompare, Trash2, TriangleAlert } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { rememberRoutine } from "@/lib/store";
import type { RoutineSummary } from "@/lib/types";
import { useAuth } from "@/components/auth-provider";
import { ComparisonTable } from "@/components/metrics";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

export default function RoutinesPage() {
  const router = useRouter();
  const { can } = useAuth();
  const [rows, setRows] = useState<RoutineSummary[]>([]);
  const [sel, setSel] = useState<number[]>([]);
  const [cmp, setCmp] = useState<RoutineSummary[] | null>(null);

  const load = useCallback(() => api<RoutineSummary[]>("/routines").then(setRows).catch((e) => toast.error(e.message)), []);
  useEffect(() => {
    load();
  }, [load]);

  const selected = useMemo(() => rows.filter((r) => sel.includes(r.routine_id)), [rows, sel]);

  async function remove(r: RoutineSummary) {
    if (!confirm(`Delete "${r.name}" and all its versions? This cannot be undone.`)) return;
    try {
      await api(`/routines/${r.routine_id}`, { method: "DELETE" });
      toast.success("Routine deleted");
      setCmp(null);
      setSel((ids) => ids.filter((id) => id !== r.routine_id));
      load();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Delete failed");
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Routines &amp; Versions</h1>
          <p className="text-sm text-muted-foreground">Every generation, manual edit, regeneration and import creates a new validated version.</p>
        </div>
        <Button variant="outline" disabled={selected.length < 2} onClick={() => setCmp(selected)}>
          <GitCompare /> Compare selected ({selected.length})
        </Button>
      </div>
      <Card className="py-0">
        <CardContent className="p-0">
          <Table className="max-xl:block">
            <TableHeader className="max-xl:sr-only">
              <TableRow>
                <TableHead className="w-8" />
                <TableHead>Routine</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Latest</TableHead>
                <TableHead>Validation</TableHead>
                <TableHead>Utilisation</TableHead>
                <TableHead>Idle (avg)</TableHead>
                <TableHead>Created</TableHead>
                <TableHead className="text-right">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody className="max-xl:block">
              {rows.length === 0 && (
                <TableRow>
                  <TableCell colSpan={9} className="py-8 text-center text-muted-foreground">
                    No routines yet. Generate one from “Generate &amp; Compare” or ask the AI Assistant.
                  </TableCell>
                </TableRow>
              )}
              {rows.map((r) => (
                <TableRow key={r.routine_id} className="max-xl:grid max-xl:grid-cols-[auto_minmax(0,1fr)] max-xl:gap-3 max-xl:p-4 max-xl:[&>td]:p-0 max-xl:[&>td]:whitespace-normal">
                  <TableCell>
                    <input type="checkbox" aria-label={"Compare " + r.name} className="size-5" checked={sel.includes(r.routine_id)} onChange={() => { setCmp(null); setSel((s) => (s.includes(r.routine_id) ? s.filter((x) => x !== r.routine_id) : [...s, r.routine_id])); }} />
                  </TableCell>
                  <TableCell className="font-medium whitespace-normal [overflow-wrap:anywhere]">
                    #{r.routine_id} {r.name}
                    {r.batch_codes?.length ? <span className="block text-xs text-muted-foreground">Batches {r.batch_codes.join(", ")}</span> : null}
                  </TableCell>
                  <TableCell className="max-xl:col-span-2 max-xl:flex max-xl:flex-wrap max-xl:items-center max-xl:gap-1"><span className="mr-auto text-muted-foreground xl:hidden">Status</span>
                    <Badge variant={r.status === "published" ? "default" : "secondary"} className="capitalize">
                      {r.status}
                    </Badge>
                  </TableCell>
                  <TableCell className="max-xl:col-span-2 max-xl:flex max-xl:flex-wrap max-xl:items-center max-xl:gap-1"><span className="mr-auto text-muted-foreground xl:hidden">Version</span>
                    v{r.version_no} <span className="text-xs text-muted-foreground">({r.versions} total)</span>
                  </TableCell>
                  <TableCell className="max-xl:col-span-2 max-xl:flex max-xl:flex-wrap max-xl:items-center max-xl:gap-1"><span className="mr-auto text-muted-foreground xl:hidden">Validation</span>
                    {r.is_valid ? (
                      <span className="flex items-center gap-1 text-emerald-700">
                        <CheckCircle2 className="size-4" /> Conflict-free
                      </span>
                    ) : (
                      <span className="flex items-center gap-1 text-red-700">
                        <TriangleAlert className="size-4" /> {r.metrics.total_conflicts} conflict(s)
                      </span>
                    )}
                  </TableCell>
                  <TableCell className="max-xl:col-span-2 max-xl:flex max-xl:flex-wrap max-xl:items-center max-xl:gap-1"><span className="mr-auto text-muted-foreground xl:hidden">Room use</span>{r.metrics.room_utilization}%</TableCell>
                  <TableCell className="max-xl:col-span-2 max-xl:flex max-xl:flex-wrap max-xl:items-center max-xl:gap-1"><span className="mr-auto text-muted-foreground xl:hidden">Average idle time</span>{r.metrics.avg_student_idle_hours_per_week} h/wk</TableCell>
                  <TableCell className="max-xl:col-span-2 max-xl:flex max-xl:flex-wrap max-xl:items-center max-xl:gap-1"><span className="mr-auto text-muted-foreground xl:hidden">Created</span>{r.created_at ? new Date(r.created_at).toLocaleString() : ""}</TableCell>
                  <TableCell className="text-right max-xl:col-span-2 max-xl:space-x-2">
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        rememberRoutine(r.routine_id);
                        router.push("/timetable");
                      }}
                    >
                      <ExternalLink /> Open
                    </Button>
                    {can("committee") && r.status !== "published" && (
                      <Button size="icon-sm" variant="ghost" onClick={() => remove(r)} title="Delete routine" aria-label={`Delete routine ${r.routine_id}`}>
                        <Trash2 className="text-destructive" />
                      </Button>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
      {cmp && (
        <div className="space-y-2">
          <h2 className="text-lg font-semibold">Comparison</h2>
          <ComparisonTable
            options={cmp}
            onOpen={(o) => {
              rememberRoutine(o.routine_id);
              router.push("/timetable");
            }}
          />
        </div>
      )}
    </div>
  );
}
