"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Bot, BookOpen, Building2, CalendarCheck2, CheckCircle2, GraduationCap, ListChecks, Loader2, Sparkles, TriangleAlert, Users } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { rememberRoutine } from "@/lib/store";
import { DAY_SHORT, type Metrics } from "@/lib/types";
import { useAuth } from "@/components/auth-provider";
import { Bars } from "@/components/metrics";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

type Dash = {
  academic_session: { id: number; name: string; working_days: number[]; day_start: string; day_end: string; breaks: { label: string; start: string; end: string }[] };
  counts: Record<string, number>;
  weekly_contact_hours: number;
  room_types: Record<string, number>;
  latest_routines: { id: number; name: string; status: string; is_valid: boolean; version_no: number; metrics: Metrics; created_at: string }[];
  published: { routine_id: number; routine_name: string; version_no: number; metrics: Metrics; published_at: string } | null;
};

export default function Dashboard() {
  const { user, can } = useAuth();
  const [d, setD] = useState<Dash | null>(null);

  useEffect(() => {
    api<Dash>("/dashboard").then(setD).catch((e) => toast.error(e.message));
  }, []);

  if (!d)
    return (
      <div className="flex items-center justify-center p-10 text-muted-foreground">
        <Loader2 className="mr-2 animate-spin" /> Loading dashboard…
      </div>
    );

  const tiles = [
    { label: "Batches", value: d.counts.batches, sub: `${d.counts.students} students`, icon: GraduationCap, href: "/batches" },
    { label: "Faculty", value: d.counts.faculty, sub: "teaching staff", icon: Users, href: "/faculty" },
    { label: "Rooms & labs", value: d.counts.rooms, sub: Object.entries(d.room_types).map(([k, v]) => `${v} ${k}`).slice(0, 2).join(", "), icon: Building2, href: "/rooms" },
    { label: "Course assignments", value: d.counts.assignments, sub: `${d.weekly_contact_hours} contact h/week`, icon: BookOpen, href: "/assignments" },
    { label: "Active rules", value: d.counts.constraints, sub: "committee constraints", icon: ListChecks, href: "/constraints" },
    { label: "Routines", value: d.counts.routines, sub: "generated options", icon: CalendarCheck2, href: "/routines" },
  ];
  const s = d.academic_session;
  const pm = d.published?.metrics;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Welcome, {user?.full_name.split(" ")[0]}</h1>
          <p className="text-sm text-muted-foreground">
            {s.name} · {s.working_days.map((x) => DAY_SHORT[x]).join(", ")} · {s.day_start}–{s.day_end}
            {s.breaks.length > 0 && ` · ${s.breaks.map((b) => `${b.label} ${b.start}–${b.end}`).join(", ")}`}
          </p>
        </div>
        {can("committee") && (
          <div className="flex gap-2">
            <Link href="/assistant">
              <Button variant="outline">
                <Bot /> Ask the assistant
              </Button>
            </Link>
            <Link href="/generate">
              <Button>
                <Sparkles /> Generate routines
              </Button>
            </Link>
          </div>
        )}
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        {tiles.map((t) => (
          <Link key={t.label} href={t.href}>
            <Card className="h-full transition hover:border-blue-400 hover:shadow-sm">
              <CardContent className="space-y-1 p-4">
                <div className="flex items-center justify-between text-muted-foreground">
                  <span className="text-xs font-medium uppercase tracking-wide">{t.label}</span>
                  <t.icon className="size-4" />
                </div>
                <p className="text-3xl font-semibold tabular-nums">{t.value}</p>
                <p className="truncate text-xs text-muted-foreground">{t.sub}</p>
              </CardContent>
            </Card>
          </Link>
        ))}
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <CalendarCheck2 className="size-5" /> Published routine
            </CardTitle>
            <CardDescription>{d.published ? `${d.published.routine_name} · v${d.published.version_no} · ${new Date(d.published.published_at).toLocaleDateString()}` : "Nothing published yet for this session."}</CardDescription>
          </CardHeader>
          {pm && (
            <CardContent className="space-y-4">
              <div className="grid grid-cols-3 gap-2 text-center">
                <div className="rounded-md bg-emerald-50 p-2">
                  <p className="text-xl font-semibold text-emerald-700">{pm.total_conflicts}</p>
                  <p className="text-[11px] text-muted-foreground">conflicts</p>
                </div>
                <div className="rounded-md bg-blue-50 p-2">
                  <p className="text-xl font-semibold text-blue-800">{pm.room_utilization_used_rooms}%</p>
                  <p className="text-[11px] text-muted-foreground">utilisation of used rooms</p>
                </div>
                <div className="rounded-md bg-amber-50 p-2">
                  <p className="text-xl font-semibold text-amber-700">{pm.avg_student_idle_hours_per_week}h</p>
                  <p className="text-[11px] text-muted-foreground">avg student idle/week</p>
                </div>
              </div>
              <div>
                <p className="mb-1 text-sm font-medium">Classes per day</p>
                <Bars data={pm.daily_distribution} />
              </div>
              <Link href="/published">
                <Button variant="outline" size="sm">
                  View published routine
                </Button>
              </Link>
            </CardContent>
          )}
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Recent routines</CardTitle>
            <CardDescription>Latest generated options and their validation status.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            {d.latest_routines.length === 0 && <p className="text-sm text-muted-foreground">No routines yet.</p>}
            {d.latest_routines.map((r) => (
              <Link key={r.id} href="/timetable" onClick={() => rememberRoutine(r.id)} className="flex items-center gap-3 rounded-md border p-2.5 text-sm hover:bg-muted">
                {r.is_valid ? <CheckCircle2 className="size-4 shrink-0 text-emerald-600" /> : <TriangleAlert className="size-4 shrink-0 text-red-600" />}
                <span className="flex-1 truncate">
                  #{r.id} {r.name} <span className="text-muted-foreground">v{r.version_no}</span>
                </span>
                {r.status === "published" && <Badge>Published</Badge>}
                <span className="text-xs text-muted-foreground">{r.metrics.room_utilization}% util.</span>
              </Link>
            ))}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
