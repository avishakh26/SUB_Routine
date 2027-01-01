"use client";

import { useState } from "react";
import { AlertTriangle, FlaskConical, Lock, BookOpen } from "lucide-react";
import { cn } from "@/lib/utils";
import type { ClassItem, GridInfo } from "@/lib/types";

export type GridRow = {
  key: string;
  label: string;
  sublabel?: string;
  day: number;
  classes: ClassItem[];
  /** entity this row represents (used to infer room reassignment when dropping in room views) */
  roomId?: number;
};

export type ShowFields = { batch?: boolean; faculty?: boolean; room?: boolean; merged?: boolean };

/** "Batch 87", "Batch 87 · Sec A", "Batch 87 · Sec A+B" */
export function whoLabel(c: { batch_code: string; section_label?: string }) {
  return c.section_label ? `Batch ${c.batch_code} · Sec ${c.section_label}` : `Batch ${c.batch_code}`;
}

function lanes(classes: ClassItem[]): Map<number, number> {
  const sorted = [...classes].sort((a, b) => a.start_slot - b.start_slot || b.num_slots - a.num_slots);
  const ends: number[] = [];
  const out = new Map<number, number>();
  for (const c of sorted) {
    let lane = ends.findIndex((e) => e <= c.start_slot);
    if (lane === -1) {
      lane = ends.length;
      ends.push(0);
    }
    ends[lane] = c.start_slot + c.num_slots;
    out.set(c.id, lane);
  }
  return out;
}

function breakRuns(slots: number[]): [number, number][] {
  const runs: [number, number][] = [];
  for (const s of [...slots].sort((a, b) => a - b)) {
    const last = runs[runs.length - 1];
    if (last && last[1] === s) last[1] = s + 1;
    else runs.push([s, s + 1]);
  }
  return runs;
}

export function TimetableGrid({
  grid,
  rows,
  show,
  editable,
  onDropClass,
  onClassClick,
  selectedKeys,
  compact,
}: {
  grid: GridInfo;
  rows: GridRow[];
  show: ShowFields;
  editable?: boolean;
  onDropClass?: (classId: number, day: number, slot: number, row: GridRow) => void;
  onClassClick?: (c: ClassItem) => void;
  selectedKeys?: Set<string>;
  compact?: boolean;
}) {
  const n = grid.slots.length;
  const template = `var(--day-width, ${compact ? 92 : 112}px) repeat(${n}, minmax(0, 1fr))`;
  const minWidth = Math.max(900, (compact ? 92 : 112) + n * (compact ? 54 : 68));
  const [over, setOver] = useState<string | null>(null);
  const [dragging, setDragging] = useState<number | null>(null);

  return (
    <div className="timetable-grid overflow-x-auto rounded-lg border bg-background print:overflow-visible">
      <div className="print:min-w-0!" style={{ minWidth }}>
        {/* header */}
        <div className="sticky top-0 z-10 grid border-b bg-sidebar text-xs font-medium text-muted-foreground" style={{ gridTemplateColumns: template }}>
          <div className="sticky left-0 z-10 bg-sidebar px-2 py-1.5">Day</div>
          {grid.slots.map((s) => (
            <div key={s.index} className="border-l px-1 py-3 text-center tabular-nums">
              {s.start}
            </div>
          ))}
        </div>
        {rows.map((row) => {
          const ln = lanes(row.classes);
          const laneCount = Math.max(1, ...[...ln.values()].map((v) => v + 1));
          const brk = grid.breaks[String(row.day)] ?? [];
          const brkSet = new Set(brk);
          return (
            <div
              key={row.key}
              className="grid break-inside-avoid border-b last:border-b-0"
              style={{ gridTemplateColumns: template, gridTemplateRows: `repeat(${laneCount}, minmax(${compact ? 76 : 96}px, auto))` }}
            >
              <div className="sticky left-0 z-[2] flex flex-col justify-center border-r bg-sidebar px-2 text-xs" style={{ gridRow: `1 / span ${laneCount}`, gridColumn: 1 }}>
                <span className="font-semibold">{row.label}</span>
                {row.sublabel && <span className="text-[10px] text-muted-foreground">{row.sublabel}</span>}
              </div>
              {/* background cells (free periods / drop targets) */}
              {grid.slots.map((s) =>
                brkSet.has(s.index) ? null : (
                  <div
                    key={`bg-${s.index}`}
                    style={{ gridRow: `1 / span ${laneCount}`, gridColumn: s.index + 2 }}
                    className={cn(
                      "border-l border-dashed border-muted-foreground/15",
                      editable && dragging !== null && "bg-emerald-50/40",
                      over === `${row.key}:${s.index}` && "bg-emerald-200/70",
                    )}
                    onDragOver={(e) => {
                      if (!editable) return;
                      e.preventDefault();
                      setOver(`${row.key}:${s.index}`);
                    }}
                    onDragLeave={() => setOver((o) => (o === `${row.key}:${s.index}` ? null : o))}
                    onDrop={(e) => {
                      e.preventDefault();
                      setOver(null);
                      setDragging(null);
                      if (!editable) return;
                      const id = Number(e.dataTransfer.getData("text/class-id"));
                      if (id && onDropClass) onDropClass(id, row.day, s.index, row);
                    }}
                    title={editable ? `Drop here: ${grid.day_names[String(row.day)]} ${s.start}` : "Free period"}
                  />
                ),
              )}
              {breakRuns(brk).map(([a, b]) => (
                <div
                  key={`br-${a}`}
                  style={{ gridRow: `1 / span ${laneCount}`, gridColumn: `${a + 2} / span ${b - a}` }}
                  className="flex items-center justify-center border-l bg-[repeating-linear-gradient(135deg,var(--color-zinc-100)_0px,var(--color-zinc-100)_6px,var(--color-zinc-200)_6px,var(--color-zinc-200)_12px)] text-center text-[10px] font-medium text-zinc-600"
                >
                  <span className="rotate-0 px-1">{grid.break_labels[`${row.day}:${a}`] ?? "Break"}</span>
                </div>
              ))}
              {row.classes.map((c) => {
                const lab = c.course_type === "Lab";
                const bad = c.conflicts.length > 0;
                return (
                  <button
                    key={c.id}
                    type="button"
                    draggable={editable}
                    onDragStart={(e) => {
                      e.dataTransfer.setData("text/class-id", String(c.id));
                      e.dataTransfer.effectAllowed = "move";
                      setDragging(c.id);
                    }}
                    onDragEnd={() => {
                      setDragging(null);
                      setOver(null);
                    }}
                    onClick={() => onClassClick?.(c)}
                    style={{ gridRow: (ln.get(c.id) ?? 0) + 1, gridColumn: `${c.start_slot + 2} / span ${c.num_slots}` }}
                    className={cn(
                      "relative z-[1] m-1 flex flex-col gap-0.5 overflow-hidden rounded-lg border px-2 py-2 text-left text-xs leading-snug print:m-0.5 print:gap-0 print:py-1 transition-shadow hover:shadow-sm",
                      lab ? "border-[#2f9c78]/40 bg-[#0f2f2a] text-[#a7f0d4] print:bg-[#eaf5f1] print:text-[#14604a]" : "border-[#8b6ce8]/45 bg-[#22174a] text-[#ddd3ff] print:bg-[#f0effc] print:text-[#342d8f]",
                      bad && "border-red-500 bg-red-50 ring-2 ring-red-400",
                      selectedKeys?.has(c.key) && "ring-2 ring-amber-400",
                      editable && "cursor-grab active:cursor-grabbing",
                      dragging === c.id && "opacity-40",
                    )}
                    title={`${c.course_code} ${c.course_name}\n${c.day_name} ${c.start_time}–${c.end_time}\n${c.faculty_name}\nRoom ${c.room_number} (${c.room_type})\n${whoLabel(c)} (${c.student_count} students)${c.is_merged ? " · merged" : ""}${bad ?`\n⚠ ${c.conflicts.join(", ")}` : ""}`}
                  >
                    <span className="flex items-center gap-1 font-semibold">
                      {lab ? <FlaskConical className="size-3 shrink-0" /> : <BookOpen className="size-3 shrink-0" />}
                      <span className="truncate">{c.course_code}</span>
                      {c.locked && <Lock className="size-2.5 shrink-0 opacity-60" />}
                      {bad && <AlertTriangle className="ml-auto size-3 shrink-0 text-red-600" />}
                    </span>
                    <span className="truncate">{c.course_name}</span>
                    {show.batch && <span className="truncate font-medium">{whoLabel(c)}</span>}
                    {show.merged && c.is_merged && (
                      <span className="w-fit max-w-full truncate rounded bg-amber-100 px-1 text-[10px] font-medium text-amber-900">
                        {c.section_label ? `Merged: Sec ${c.section_label}` : "All sections together"}
                      </span>
                    )}
                    {show.faculty && <span className="truncate opacity-80">{c.faculty_name}</span>}
                    {show.room && (
                      <span className="truncate opacity-80">
                        Rm {c.room_number} · {c.room_type}
                      </span>
                    )}
                    <span className="truncate tabular-nums opacity-70">
                      {c.start_time}–{c.end_time}
                    </span>
                  </button>
                );
              })}
            </div>
          );
        })}
        {rows.length === 0 && <div className="p-8 text-center text-sm text-muted-foreground">No classes match the current filters.</div>}
      </div>
    </div>
  );
}

export function Legend() {
  return (
    <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
      <span className="flex items-center gap-1">
        <span className="size-3 rounded bg-[#22174a] ring-1 ring-[#8b6ce8]" /> Theory
      </span>
      <span className="flex items-center gap-1">
        <span className="size-3 rounded bg-[#0f2f2a] ring-1 ring-[#2f9c78]" /> Lab session
      </span>
      <span className="flex items-center gap-1">
        <span className="size-3 rounded border bg-zinc-200" /> Break
      </span>
      <span className="flex items-center gap-1">
        <span className="size-3 rounded border border-dashed" /> Free period
      </span>
      <span className="flex items-center gap-1">
        <span className="size-3 rounded border-2 border-red-500 bg-red-50" /> Conflict
      </span>
      <span className="flex items-center gap-1">
        <Lock className="size-3" /> Manually placed
      </span>
    </div>
  );
}
