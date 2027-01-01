"use client";

import { Select } from "@base-ui/react/select";
import { CalendarDays, Check, ChevronDown, History } from "lucide-react";
import type { RoutineSummary } from "@/lib/types";

function batches(codes: string[] = []) {
  if (!codes.length) return "";
  if (codes.length === 1) return "Batch " + codes[0];
  const consecutive = codes.every((code, i) => String(Number(codes[0]) + i) === code);
  return "Batches " + (consecutive ? codes[0] + "–" + codes.at(-1) : codes.join(", "));
}

function describe(r: RoutineSummary) {
  const title = r.name.replace(/^(?:Assistant routine|Routine)\s*[–-]\s*Option [A-Z]:\s*/i, "");
  const source = /^Assistant routine\s*[–-]/i.test(r.name) ? "Assistant" : "";
  return {
    value: String(r.routine_id),
    title,
    subtitle: [batches(r.batch_codes), "v" + r.version_no, source, r.status === "published" && "Published"].filter(Boolean).join(" · "),
  };
}

type Props = {
  routines: RoutineSummary[];
  selected: number | null;
  disabled: boolean;
  onChange: (id: number | null) => void;
};

export function RoutinePicker({ routines, selected, disabled, onChange }: Props) {
  const items = [
    { value: "latest", title: "Latest routine", subtitle: "Follow the most recent schedule" },
    ...routines.map(describe),
  ];
  const current = items.find((item) => item.value === String(selected)) ?? items[0];

  return (
    <Select.Root value={current.value} disabled={disabled}
      onValueChange={(value) => onChange(value && value !== "latest" ? Number(value) : null)}>
      <Select.Trigger
        aria-label={`Working routine: ${current.title}${selected ? " #" + selected : ""}`}
        className="group flex w-full min-w-0 items-center gap-3 rounded-2xl border border-primary/30 bg-gradient-to-br from-[#261947] to-[#15102c] px-3.5 py-2.5 text-left shadow-sm transition-colors hover:border-primary/60 focus-visible:ring-2 focus-visible:ring-primary/60 focus-visible:outline-none disabled:opacity-60 sm:w-96 sm:max-w-full">
        <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-primary/15 text-[#c6b5ff]">
          <CalendarDays className="size-[19px]" />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block text-xs text-muted-foreground">Working routine</span>
          <span className="block truncate text-sm font-semibold">{current.title}</span>
        </span>
        {selected != null && <span className="rounded-lg bg-white/5 px-2 py-1 text-xs font-medium text-[#d7caff] tabular-nums">#{selected}</span>}
        <Select.Icon className="text-muted-foreground transition-transform group-aria-expanded:rotate-180">
          <ChevronDown className="size-4" />
        </Select.Icon>
      </Select.Trigger>
      <Select.Portal>
        <Select.Positioner align="end" sideOffset={8} alignItemWithTrigger={false} className="z-[70]">
          <Select.Popup className="w-(--anchor-width) max-w-[calc(100vw-1.5rem)] overflow-hidden rounded-2xl border border-primary/25 bg-[#15102b] p-1.5 text-foreground shadow-2xl shadow-black/60">
            <Select.List aria-label="Available routines" className="max-h-[min(24rem,calc(var(--available-height)-1rem))] space-y-1 overflow-y-auto overscroll-contain [scrollbar-width:thin]">
              {items.map(({ value, title, subtitle }) => (
                <Select.Item key={value} value={value} label={title}
                  className="flex cursor-pointer items-center gap-3 rounded-xl px-3 py-2.5 outline-none data-highlighted:bg-white/10 data-selected:bg-primary/20 data-selected:ring-1 data-selected:ring-primary/30 data-selected:ring-inset">
                  <span className="grid min-h-8 min-w-10 shrink-0 place-items-center rounded-lg bg-white/5 px-1.5 text-xs font-medium text-[#c9baff] tabular-nums">
                    {value === "latest" ? <History className="size-4" /> : "#" + value}
                  </span>
                  <Select.ItemText className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                    <span className="block text-sm leading-snug font-medium">{title}</span>
                    <span className="mt-0.5 block text-xs leading-snug text-muted-foreground">{subtitle}</span>
                  </Select.ItemText>
                  <Select.ItemIndicator className="shrink-0 text-[#cebfff]"><Check className="size-4" /></Select.ItemIndicator>
                </Select.Item>
              ))}
            </Select.List>
          </Select.Popup>
        </Select.Positioner>
      </Select.Portal>
    </Select.Root>
  );
}
