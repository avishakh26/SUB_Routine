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
  const allowed = !needed || !user || can(needed); // while signing in, render: the loading overlay covers it

  const nav = (
    <nav className="space-y-3.5">
      {NAV.map((sec) => (
        <div key={sec.section}>
          <p className="px-2.5 pb-1 text-[11px] font-medium text-muted-foreground">{sec.section}</p>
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
                    "flex items-center gap-2.5 rounded-full px-2.5 py-1.5 text-[13px] text-sidebar-foreground transition-colors hover:bg-secondary",
                    active && "bg-sidebar-accent font-medium text-sidebar-accent-foreground ring-1 ring-primary/40 hover:bg-sidebar-accent",
                  )}
                >
                  <i.icon className="size-3.5 shrink-0" />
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
          "fixed inset-y-0 left-0 z-40 w-56 shrink-0 overflow-y-auto border-r bg-sidebar p-3 transition-transform lg:sticky lg:top-0 lg:h-screen lg:translate-x-0 print:hidden",
          open ? "translate-x-0" : "-translate-x-full",
        )}
      >
        <div className="mb-5 flex items-center gap-2 px-1">
          {/* only the crest of the university logo; the full lockup is too wide for the sidebar */}
          <svg viewBox="12 14 222 254" role="img" aria-label="Stamford University Bangladesh" className="h-10 w-9 shrink-0 rounded-lg bg-[#262163]">
            <image href="/stamford-logo.svg" width="731" height="282" />
          </svg>
          <div className="min-w-0 leading-tight">
            <p className="text-[13px] font-semibold whitespace-nowrap">Routine Committee</p>
            <p className="truncate text-[11px] text-muted-foreground">Stamford University</p>
          </div>
        </div>
        {nav}
      </aside>
      {open && <div className="fixed inset-0 z-30 bg-black/30 lg:hidden" onClick={() => setOpen(false)} />}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b bg-background/95 px-4 md:px-8 backdrop-blur print:hidden">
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
        <main className="min-w-0 flex-1 p-4 md:p-8">
          {allowed ? children : <p className="text-sm text-muted-foreground">Your account does not have access to this page.</p>}
        </main>
      </div>
    </div>
  );
}
