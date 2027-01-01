"use client";

import { BarChart3 } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { Metrics, RoutineSummary } from "@/lib/types";
import { cn } from "@/lib/utils";

export function Bars({ data, unit = "", max }: { data: Record<string, number>; unit?: string; max?: number }) {
  const m = max ?? Math.max(1, ...Object.values(data));
  return (
    <div className="space-y-2">
      {Object.entries(data).map(([k, v]) => (
        <div key={k} className="flex items-center gap-2 text-xs">
          <span className="w-28 shrink-0 truncate text-muted-foreground" title={k}>
            {k}
          </span>
          <div className="h-2 flex-1 rounded-full bg-muted">
            <div className="h-2 rounded-full bg-primary" style={{ width: `${Math.min(100, (v / m) * 100)}%` }} />
          </div>
          <span className="w-12 text-right tabular-nums">
            {v}
            {unit}
          </span>
        </div>
      ))}
    </div>
  );
}

export function MetricsPanel({ metrics }: { metrics: Metrics }) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="flex items-center gap-2 text-sm">
          <BarChart3 className="size-4" /> Quality metrics
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-5 text-sm">
        <div className="grid grid-cols-2 gap-2">
          <Stat label="Classes" value={`${metrics.classes_scheduled}/${metrics.sessions_required}`} />
          <Stat label="Room utilisation" value={`${metrics.room_utilization}%`} />
          <Stat label="Rooms used" value={`${metrics.rooms_used}/${metrics.rooms_total}`} />
          <Stat label="Avg student idle" value={`${metrics.avg_student_idle_hours_per_week} h/wk`} />
          <Stat label="Faculty idle" value={`${metrics.faculty_idle_hours_total} h`} />
          <Stat label="Preferences met" value={`${metrics.preference_satisfaction}%`} />
        </div>
        <div>
          <p className="mb-1 font-medium">Classes per day</p>
          <Bars data={metrics.daily_distribution} />
        </div>
        <div>
          <p className="mb-1 font-medium">Faculty workload (h/week)</p>
          <Bars data={metrics.faculty_workload} unit="h" />
        </div>
      </CardContent>
    </Card>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-md bg-muted/60 p-2">
      <p className="text-xs uppercase tracking-wide text-muted-foreground">{label}</p>
      <p className="text-sm font-semibold tabular-nums">{value}</p>
    </div>
  );
}

type RowDef = { label: string; get: (m: Metrics) => number | string; better?: "low" | "high"; num?: (m: Metrics) => number };

const ROWS: RowDef[] = [
  { label: "Total conflicts", get: (m) => m.total_conflicts, better: "low", num: (m) => m.total_conflicts },
  { label: "Unscheduled classes", get: (m) => (m.unscheduled.length ? m.unscheduled.join(", ") : "None"), better: "low", num: (m) => m.unscheduled.length },
  { label: "Room utilisation (all rooms)", get: (m) => `${m.room_utilization}%`, better: "high", num: (m) => m.room_utilization },
  { label: "Utilisation of rooms used", get: (m) => `${m.room_utilization_used_rooms}%`, better: "high", num: (m) => m.room_utilization_used_rooms },
  { label: "Rooms used", get: (m) => `${m.rooms_used} / ${m.rooms_total}`, better: "low", num: (m) => m.rooms_used },
  { label: "Avg student idle time", get: (m) => `${m.avg_student_idle_hours_per_week} h/week`, better: "low", num: (m) => m.avg_student_idle_hours_per_week },
  { label: "Faculty idle time (total)", get: (m) => `${m.faculty_idle_hours_total} h`, better: "low", num: (m) => m.faculty_idle_hours_total },
  { label: "Faculty workload spread (σ)", get: (m) => `${m.faculty_workload_stdev} h`, better: "low", num: (m) => m.faculty_workload_stdev },
  { label: "Max faculty hours in a day", get: (m) => `${m.faculty_max_daily_hours} h`, better: "low", num: (m) => m.faculty_max_daily_hours },
  { label: "Daily load imbalance (σ)", get: (m) => `${m.daily_balance_stdev} h`, better: "low", num: (m) => m.daily_balance_stdev },
  { label: "Preferences satisfied", get: (m) => `${m.preference_satisfaction}%`, better: "high", num: (m) => m.preference_satisfaction },
];

export function ComparisonTable({ options, onOpen }: { options: RoutineSummary[]; onOpen?: (o: RoutineSummary) => void }) {
  const best = (r: RowDef) => {
    if (!r.num || !r.better) return null;
    const vals = options.map((o) => r.num!(o.metrics));
    return r.better === "low" ? Math.min(...vals) : Math.max(...vals);
  };
  return (
    <div className="overflow-x-auto rounded-lg border bg-background">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b bg-muted/50">
            <th className="p-3 text-left font-medium">Metric</th>
            {options.map((o) => (
              <th key={o.routine_id} className="min-w-48 p-3 text-left align-top font-medium">
                <p>{o.strategy_label}</p>
                <p className="text-xs font-normal text-muted-foreground">{o.strategy_description}</p>
                <p className={cn("mt-1 text-xs font-semibold", o.is_valid ? "text-emerald-700" : "text-red-700")}>{o.is_valid ? "✓ Validated conflict-free" : "✗ NOT valid"}</p>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {ROWS.map((r) => {
            const b = best(r);
            return (
              <tr key={r.label} className="border-b last:border-0">
                <td className="p-3 text-muted-foreground">{r.label}</td>
                {options.map((o) => (
                  <td key={o.routine_id} className={cn("p-3 tabular-nums", b !== null && r.num!(o.metrics) === b && options.length > 1 && "font-semibold text-emerald-700")}>
                    {r.get(o.metrics)}
                  </td>
                ))}
              </tr>
            );
          })}
          <tr className="border-b">
            <td className="p-3 align-top text-muted-foreground">Daily class distribution</td>
            {options.map((o) => (
              <td key={o.routine_id} className="p-3">
                <Bars data={o.metrics.daily_distribution} />
              </td>
            ))}
          </tr>
          <tr className="border-b">
            <td className="p-3 align-top text-muted-foreground">Faculty workload</td>
            {options.map((o) => (
              <td key={o.routine_id} className="p-3">
                <Bars data={o.metrics.faculty_workload} unit="h" />
              </td>
            ))}
          </tr>
          {onOpen && (
            <tr>
              <td />
              {options.map((o) => (
                <td key={o.routine_id} className="p-3">
                  <button onClick={() => onOpen(o)} className="rounded-md bg-primary px-4 py-2.5 text-sm font-medium text-primary-foreground hover:bg-primary/90">
                    Open in editor →
                  </button>
                </td>
              ))}
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
