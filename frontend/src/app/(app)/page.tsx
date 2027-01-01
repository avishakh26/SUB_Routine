"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Bot, BookOpen, Building2, CalendarCheck2, CheckCircle2, GraduationCap, ListChecks, Loader2, Sparkles, TriangleAlert, Users } from "lucide-react";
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
  const [error, setError] = useState("");
  const [d, setD] = useState<Dash | null>(null);

  useEffect(() => {
    api<Dash>("/dashboard").then(setD).catch((e) => setError(e.message));
  }, []);

  if (error) return <p role="alert" className="text-destructive">{error}</p>;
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
    <div className="mx-auto max-w-6xl space-y-8 pb-8">
      <div className="relative flex flex-col items-center gap-6 overflow-hidden rounded-3xl border bg-[radial-gradient(120%_140%_at_0%_0%,rgb(108_31_190/0.45),transparent_60%),radial-gradient(90%_120%_at_100%_100%,rgb(245_88_170/0.18),transparent_60%)] px-6 py-12 text-center">
        <div className="max-w-full space-y-3 [overflow-wrap:anywhere]">
          <h1 className="text-3xl font-medium tracking-tight md:text-4xl">
            Welcome, <span className="text-gradient font-semibold">{user?.full_name.split(" ")[0]}</span>
          </h1>
          <p className="text-sm text-muted-foreground">
            {s.name} · {s.working_days.map((x) => DAY_SHORT[x]).join(", ")} · {s.day_start}–{s.day_end}
            {s.breaks.length > 0 && ` · ${s.breaks.map((b) => `${b.label} ${b.start}–${b.end}`).join(", ")}`}
          </p>
        </div>
        {can("committee") && (
          <div className="flex flex-wrap justify-center gap-3">
            <Button nativeButton={false} render={<Link href="/assistant" />} variant="outline" className="h-11 px-5">
              <Bot /> Ask the assistant
            </Button>
            <Button nativeButton={false} render={<Link href="/generate" />} className="h-11 px-5">
              <Sparkles /> Generate routines
            </Button>
          </div>
        )}
      </div>

      <div className="grid gap-6 sm:grid-cols-2 xl:grid-cols-3">
        {tiles.map((t) => (
          <Link key={t.label} href={t.href}>
            <Card className="h-full transition hover:-translate-y-0.5 hover:ring-primary/60">
              <CardContent className="space-y-3 px-6 py-2">
                <div className="flex items-center justify-between text-muted-foreground">
                  <span className="text-xs font-medium">{t.label}</span>
                  <span className="rounded-full bg-accent p-2 text-accent-foreground">
                    <t.icon className="size-4" />
                  </span>
                </div>
                <p className="text-3xl font-semibold tabular-nums">{t.value}</p>
                <p className="truncate text-xs text-muted-foreground">{t.sub}</p>
              </CardContent>
            </Card>
          </Link>
        ))}
      </div>

      <div className="grid items-start gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <CalendarCheck2 className="size-5" /> Published routine
            </CardTitle>
            <CardDescription>{d.published ? `${d.published.routine_name} · v${d.published.version_no} · ${new Date(d.published.published_at).toLocaleDateString()}` : "Nothing published yet for this session."}</CardDescription>
          </CardHeader>
          {pm && (
            <CardContent className="space-y-6">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 text-center">
                <div className="rounded-xl bg-emerald-50 px-2 py-4">
                  <p className="text-xl font-semibold text-emerald-700">{pm.total_conflicts}</p>
                  <p className="text-xs text-muted-foreground">conflicts</p>
                </div>
                <div className="rounded-xl bg-accent px-2 py-4">
                  <p className="text-xl font-semibold text-accent-foreground">{pm.room_utilization_used_rooms}%</p>
                  <p className="text-xs text-muted-foreground">utilisation of used rooms</p>
                </div>
                <div className="rounded-xl bg-amber-50 px-2 py-4">
                  <p className="text-xl font-semibold text-amber-700">{pm.avg_student_idle_hours_per_week}h</p>
                  <p className="text-xs text-muted-foreground">avg student idle/week</p>
                </div>
              </div>
              <div>
                <p className="mb-1 text-sm font-medium">Classes per day</p>
                <Bars data={pm.daily_distribution} />
              </div>
              <Button nativeButton={false} render={<Link href="/published" />} variant="outline" size="sm">
                View published routine
              </Button>
            </CardContent>
          )}
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Recent routines</CardTitle>
            <CardDescription>Latest generated options and their validation status.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {d.latest_routines.length === 0 && <p className="text-sm text-muted-foreground">No routines yet.</p>}
            {d.latest_routines.map((r) => (
              <Link key={r.id} href="/timetable" onClick={() => rememberRoutine(r.id)} className="flex items-center gap-3 rounded-2xl border p-4 text-sm hover:bg-muted">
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
