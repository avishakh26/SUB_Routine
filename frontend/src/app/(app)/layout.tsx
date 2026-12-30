"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import {
  Bot,
  BookOpen,
  Building2,
  CalendarCheck2,
  CalendarRange,
  GraduationCap,
  LayoutDashboard,
  Link2,
  ListChecks,
  Loader2,
  LogOut,
  Menu,
  Settings,
  Sparkles,
  Users,
} from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { Role } from "@/lib/types";

const NAV: { section: string; items: { href: string; label: string; icon: React.ElementType; role?: Role }[] }[] = [
  {
    section: "Overview",
    items: [
      { href: "/", label: "Dashboard", icon: LayoutDashboard },
      { href: "/published", label: "Published Routine", icon: CalendarCheck2 },
    ],
  },
  {
    section: "Scheduling",
    items: [
      { href: "/generate", label: "Generate & Compare", icon: Sparkles, role: "committee" },
      { href: "/timetable", label: "Timetable Editor", icon: CalendarRange },
      { href: "/routines", label: "Routines & Versions", icon: ListChecks },
      { href: "/assistant", label: "AI Assistant", icon: Bot, role: "committee" },
    ],
  },
  {
    section: "Resources",
    items: [
      { href: "/rooms", label: "Rooms & Labs", icon: Building2 },
      { href: "/batches", label: "Batches", icon: GraduationCap },
      { href: "/courses", label: "Courses", icon: BookOpen },
      { href: "/assignments", label: "Course Assignments", icon: Link2 },
      { href: "/faculty", label: "Faculty", icon: Users },
      { href: "/constraints", label: "Rules & Constraints", icon: ListChecks },
      { href: "/settings", label: "Settings", icon: Settings },
    ],
  },
];

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const { user, loading, logout, can } = useAuth();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);

  // pages hidden from the menu for this role must not open from a typed address either
  const needed = NAV.flatMap((s) => s.items).find((i) => i.role && pathname.startsWith(i.href))?.role;
  const allowed = !needed || can(needed);

  const nav = (
    <nav className="space-y-5">
      {NAV.map((sec) => (
        <div key={sec.section}>
          <p className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-wider text-blue-200/70">{sec.section}</p>
          {sec.items
            .filter((i) => !i.role || can(i.role))
            .map((i) => {
              const active = i.href === "/" ? pathname === "/" : pathname.startsWith(i.href);
              return (
                <Link
                  key={i.href}
                  href={i.href}
                  onClick={() => setOpen(false)}
                  className={cn(
                    "flex items-center gap-2.5 rounded-md px-3 py-2 text-sm text-blue-50/90 transition hover:bg-white/10",
                    active && "bg-white/15 font-medium text-white",
                  )}
                >
                  <i.icon className="size-4" />
                  {i.label}
                </Link>
              );
            })}
        </div>
      ))}
    </nav>
  );

  return (
    <div className="flex min-h-screen">
      {(loading || !user) && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-background text-muted-foreground">
          <Loader2 className="mr-2 animate-spin" /> Loading…
        </div>
      )}
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-40 w-60 shrink-0 overflow-y-auto bg-blue-950 p-4 transition-transform lg:sticky lg:top-0 lg:h-screen lg:translate-x-0 print:hidden",
          open ? "translate-x-0" : "-translate-x-full",
        )}
      >
        <div className="mb-6 space-y-2 px-1 text-white">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/stamford-logo.svg" alt="Stamford University Bangladesh" width={731} height={282} className="w-full rounded-md" />
          <div className="px-1 leading-tight">
            <p className="font-semibold">Routine Committee</p>
            <p className="text-xs text-blue-200/80">AI Routine Generator</p>
          </div>
        </div>
        {nav}
      </aside>
      {open && <div className="fixed inset-0 z-30 bg-black/30 lg:hidden" onClick={() => setOpen(false)} />}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b bg-background/95 px-4 backdrop-blur print:hidden">
          <Button variant="ghost" size="icon" className="lg:hidden" onClick={() => setOpen(true)} aria-label="Open menu">
            <Menu />
          </Button>
          <div className="flex-1" />
          <div className="text-right text-sm leading-tight">
            <p className="font-medium">{user?.full_name}</p>
            <p className="text-xs text-muted-foreground">{user?.email}</p>
          </div>
          <Badge variant="secondary" className="capitalize">
            {user?.role}
          </Badge>
          <Button variant="ghost" size="icon" onClick={logout} aria-label="Sign out" title="Sign out">
            <LogOut />
          </Button>
        </header>
        <main className="min-w-0 flex-1 p-4 md:p-6">
          {allowed ? children : <p className="text-sm text-muted-foreground">Your account does not have access to this page.</p>}
        </main>
      </div>
    </div>
  );
}
