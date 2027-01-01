"use client";

import { AssistantChat } from "@/components/assistant-chat";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { useEffect, useState, useSyncExternalStore } from "react";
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

const subscribe = () => () => {};

function PendingRoute({ children }: { children: React.ReactNode }) {
  const hydrated = useSyncExternalStore(subscribe, () => true, () => false);
  return hydrated ? null : <div hidden>{children}</div>;
}

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const { user, loading, logout, can } = useAuth();
  const pathname = usePathname();
  const [chatOpen, setChatOpen] = useState(false);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!open) return;
    const desktop = window.matchMedia("(min-width: 64rem)");
    const close = () => setOpen(false);
    desktop.addEventListener("change", close);
    return () => desktop.removeEventListener("change", close);
  }, [open]);

  if (loading || !user) {
    return (
      <>
        <div role="status" className="flex min-h-dvh items-center justify-center text-muted-foreground">
          <Loader2 className="mr-2 animate-spin" /> Loading…
        </div>
        {/* Keep the route available for Next.js validation without starting its data effects. */}
        <PendingRoute>{children}</PendingRoute>
      </>
    );
  }

  // pages hidden from the menu for this role must not open from a typed address either
  const needed = NAV.flatMap((s) => s.items).find((i) => i.role && pathname.startsWith(i.href))?.role;
  const allowed = !needed || can(needed);

  const nav = (
    <nav className="space-y-6">
      {NAV.map((sec) => (
        <div key={sec.section}>
          <p className="px-3 pb-2 text-xs font-semibold tracking-wide text-muted-foreground">{sec.section}</p>
          {sec.items
            .filter((i) => !i.role || can(i.role))
            .map((i) => {
              const active = i.href === "/" ? pathname === "/" : pathname.startsWith(i.href);
              return (
                <Link
                  key={i.href}
                  href={i.href}
                  aria-current={active ? "page" : undefined}
                  onClick={() => setOpen(false)}
                  className={cn(
                    "flex items-center gap-3 rounded-xl px-3 py-3 text-sm text-sidebar-foreground transition-colors hover:bg-secondary",
                    active && "bg-sidebar-accent font-medium text-sidebar-accent-foreground ring-1 ring-primary/40 hover:bg-sidebar-accent",
                  )}
                >
                  <i.icon className="size-[18px] shrink-0" />
                  {i.label}
                </Link>
              );
            })}
        </div>
      ))}
    </nav>
  );

  const sidebar = (
    <>
        <div className="mb-7 flex items-center gap-3 px-1 max-lg:pr-7">
          {/* only the crest of the university logo; the full lockup is too wide for the sidebar */}
          <svg viewBox="12 14 222 254" role="img" aria-label="Stamford University Bangladesh" className="h-10 w-9 shrink-0 rounded-lg bg-[#262163]">
            <image href="/stamford-logo.svg" width="731" height="282" />
          </svg>
          <div className="min-w-0 leading-tight">
            <p className="text-sm font-semibold lg:whitespace-nowrap">Routine Committee</p>
            <p className="mt-1 truncate text-xs text-muted-foreground">Stamford University</p>
          </div>
        </div>
        {nav}
    </>
  );

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-dvh w-64 shrink-0 overflow-y-auto border-r bg-sidebar p-4 lg:block print:hidden">
        {sidebar}
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-16 items-center gap-2 sm:gap-4 border-b bg-background/95 px-4 md:px-8 backdrop-blur print:hidden">
          <Sheet open={open} onOpenChange={setOpen}>
            <SheetTrigger render={<Button variant="ghost" size="icon" className="lg:hidden" aria-label="Open menu" />}>
              <Menu />
            </SheetTrigger>
            <SheetContent side="left" className="gap-0 data-[side=left]:w-72 overflow-y-auto bg-sidebar p-4 sm:max-w-xs">
              <SheetTitle className="sr-only">Navigation</SheetTitle>
              {sidebar}
            </SheetContent>
          </Sheet>
          {can("committee") && pathname !== "/assistant" && (
            <Sheet open={chatOpen} onOpenChange={setChatOpen}>
              <SheetTrigger render={<Button variant="outline" aria-label="Ask assistant" className="max-sm:size-11 max-sm:p-0" />}>
                <Bot /><span className="hidden sm:inline">Ask assistant</span>
              </SheetTrigger>
              <SheetContent className="data-[side=right]:w-full sm:max-w-xl p-4 sm:p-6 overflow-y-auto">
                <SheetTitle className="pr-10 text-lg">Scheduling assistant</SheetTitle>
                <AssistantChat onOpenRoutine={() => setChatOpen(false)} />
              </SheetContent>
            </Sheet>
          )}
          <div className="flex-1" />
          <div className="min-w-0 text-right text-sm leading-snug">
            <p className="truncate font-medium" title={user.full_name}>{user.full_name}</p>
            <p className="truncate text-xs text-muted-foreground" title={user.email}>{user.email}</p>
          </div>
          <Badge variant="secondary" className="capitalize">
            {user?.role}
          </Badge>
          <Button variant="ghost" size="icon" onClick={logout} aria-label="Sign out" title="Sign out">
            <LogOut />
          </Button>
        </header>
        <main className="min-w-0 flex-1 p-4 sm:p-6 md:p-8 xl:p-10 print:p-0">
          {allowed ? children : <p className="text-sm text-muted-foreground">Your account does not have access to this page.</p>}
        </main>
      </div>
    </div>
  );
}
