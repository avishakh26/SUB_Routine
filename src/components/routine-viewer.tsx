"use client";

import { useMemo, useState } from "react";
import { Filter } from "lucide-react";
import { NativeSelect } from "@/components/native-select";
import { Legend, TimetableGrid, type GridRow, type ShowFields } from "@/components/timetable-grid";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { ClassItem, Room, RoomType, RoutineDetail } from "@/lib/types";

export type ViewMode = "batch" | "master" | "faculty" | "classroom" | "lab";

export const VIEW_LABELS: Record<ViewMode, string> = {
  batch: "Individual batch",
  master: "All-batch master",
  faculty: "Faculty-wise",
  classroom: "Classroom-wise",
  lab: "Laboratory-wise",
};

type Section = { key: string; title: string; subtitle?: string; rows: GridRow[]; show: ShowFields };

export function RoutineViewer({
  detail,
  rooms,
  roomTypes,
  editable,
  onDropClass,
  onClassClick,
  highlight,
}: {
  detail: RoutineDetail;
  rooms: Room[];
  roomTypes: RoomType[];
  editable?: boolean;
  onDropClass?: (classId: number, day: number, slot: number, row: GridRow) => void;
  onClassClick?: (c: ClassItem) => void;
  highlight?: Set<string>;
}) {
  const [view, setView] = useState<ViewMode>("batch");
  const [fBatch, setFBatch] = useState("");
  const [fFaculty, setFFaculty] = useState("");
  const [fRoom, setFRoom] = useState("");
  const [fDay, setFDay] = useState("");
  const [fSem, setFSem] = useState("");
  const { grid, classes } = detail;

  const options = useMemo(() => {
    const uniq = <T,>(arr: T[], key: (t: T) => string) => [...new Map(arr.map((a) => [key(a), a])).values()];
    return {
      batches: uniq(classes, (c) => String(c.batch_id)).sort((a, b) => a.batch_code.localeCompare(b.batch_code)),
      faculty: uniq(classes, (c) => String(c.faculty_id)).sort((a, b) => a.faculty_name.localeCompare(b.faculty_name)),
      semesters: [...new Set(classes.map((c) => c.semester).filter(Boolean))].sort(),
    };
  }, [classes]);

  const typeById = useMemo(() => new Map(roomTypes.map((t) => [t.id, t])), [roomTypes]);

  const filtered = classes.filter(
    (c) =>
      (!fBatch || String(c.batch_id) === fBatch) &&
      (!fFaculty || String(c.faculty_id) === fFaculty) &&
      (!fRoom || String(c.room_id) === fRoom) &&
      (!fDay || String(c.day) === fDay) &&
      (!fSem || c.semester === fSem),
  );
  const days = grid.working_days.filter((d) => !fDay || String(d) === fDay);

  const sections: Section[] = useMemo(() => {
    const out: Section[] = [];
    const dayRows = (items: ClassItem[], keyPrefix: string, roomId?: number): GridRow[] =>
      days.map((d) => ({ key: `${keyPrefix}-${d}`, label: grid.day_names[String(d)], day: d, classes: items.filter((c) => c.day === d), roomId }));
    if (view === "batch") {
      for (const b of options.batches) {
        if (fBatch && String(b.batch_id) !== fBatch) continue;
        const items = filtered.filter((c) => c.batch_id === b.batch_id);
        if (!items.length && (fFaculty || fRoom || fSem)) continue;
        out.push({ key: `b${b.batch_id}`, title: `Batch ${b.batch_code}`, subtitle: `${b.department} · ${b.semester}`, rows: dayRows(items, `b${b.batch_id}`), show: { faculty: true, room: true } });
      }
    } else if (view === "master") {
      const rows: GridRow[] = [];
      for (const d of days)
        for (const b of options.batches) {
          if (fBatch && String(b.batch_id) !== fBatch) continue;
          rows.push({ key: `m${d}-${b.batch_id}`, label: `${grid.day_short[String(d)]} · ${b.batch_code}`, sublabel: b.semester, day: d, classes: filtered.filter((c) => c.day === d && c.batch_id === b.batch_id) });
        }
      out.push({ key: "master", title: "Master routine — all batches", subtitle: detail.routine.batch_codes.join(", "), rows, show: { faculty: true, room: true } });
    } else if (view === "faculty") {
      for (const f of options.faculty) {
        if (fFaculty && String(f.faculty_id) !== fFaculty) continue;
        const items = filtered.filter((c) => c.faculty_id === f.faculty_id);
        if (!items.length) continue;
        const hours = (items.reduce((s, c) => s + c.num_slots, 0) * grid.slot_minutes) / 60;
        out.push({ key: `f${f.faculty_id}`, title: f.faculty_name, subtitle: `${f.faculty_code} · ${hours} h/week`, rows: dayRows(items, `f${f.faculty_id}`), show: { batch: true, room: true } });
      }
    } else {
      const wantLab = view === "lab";
      for (const r of [...rooms].sort((a, b) => a.number.localeCompare(b.number))) {
        const t = typeById.get(r.room_type_id);
        if (!t || t.is_lab !== wantLab || !r.is_active) continue;
        if (fRoom && String(r.id) !== fRoom) continue;
        const items = filtered.filter((c) => c.room_id === r.id);
        if (!items.length && (fBatch || fFaculty || fSem)) continue;
        const used = (items.reduce((s, c) => s + c.num_slots, 0) * grid.slot_minutes) / 60;
        out.push({ key: `r${r.id}`, title: `${r.number} · ${r.name}`, subtitle: `${t.name} · ${r.capacity} seats · ${used} h used`, rows: dayRows(items, `r${r.id}`, r.id), show: { batch: true, faculty: true } });
      }
    }
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, filtered, days, options, rooms, typeById, fBatch, fFaculty, fRoom, fSem]);

  const anyFilter = fBatch || fFaculty || fRoom || fDay || fSem;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs value={view} onValueChange={(v) => setView(v as ViewMode)}>
          <TabsList>
            {(Object.keys(VIEW_LABELS) as ViewMode[]).map((v) => (
              <TabsTrigger key={v} value={v}>
                {VIEW_LABELS[v]}
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
        <Legend />
      </div>
      <div className="flex flex-wrap items-center gap-2 rounded-lg border bg-background p-2 print:hidden">
        <Filter className="ml-1 size-4 text-muted-foreground" />
        <NativeSelect className="w-36" value={fBatch} onChange={(e) => setFBatch(e.target.value)} aria-label="Filter by batch">
          <option value="">All batches</option>
          {options.batches.map((b) => (
            <option key={b.batch_id} value={b.batch_id}>
              Batch {b.batch_code}
            </option>
          ))}
        </NativeSelect>
        <NativeSelect className="w-44" value={fFaculty} onChange={(e) => setFFaculty(e.target.value)} aria-label="Filter by faculty">
          <option value="">All faculty</option>
          {options.faculty.map((f) => (
            <option key={f.faculty_id} value={f.faculty_id}>
              {f.faculty_name}
            </option>
          ))}
        </NativeSelect>
        <NativeSelect className="w-44" value={fRoom} onChange={(e) => setFRoom(e.target.value)} aria-label="Filter by room">
          <option value="">All rooms</option>
          {rooms.map((r) => (
            <option key={r.id} value={r.id}>
              {r.number} · {r.name}
            </option>
          ))}
        </NativeSelect>
        <NativeSelect className="w-36" value={fDay} onChange={(e) => setFDay(e.target.value)} aria-label="Filter by day">
          <option value="">All days</option>
          {grid.working_days.map((d) => (
            <option key={d} value={d}>
              {grid.day_names[String(d)]}
            </option>
          ))}
        </NativeSelect>
        <NativeSelect className="w-44" value={fSem} onChange={(e) => setFSem(e.target.value)} aria-label="Filter by semester">
          <option value="">All semesters</option>
          {options.semesters.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </NativeSelect>
        {anyFilter && (
          <button
            className="px-2 text-xs text-blue-700 underline"
            onClick={() => {
              setFBatch("");
              setFFaculty("");
              setFRoom("");
              setFDay("");
              setFSem("");
            }}
          >
            Clear filters
          </button>
        )}
        <span className="ml-auto pr-2 text-xs text-muted-foreground">
          {filtered.length} of {classes.length} classes
        </span>
      </div>
      {sections.map((s) => (
        <section key={s.key} className="space-y-1.5 break-inside-avoid">
          <div className="flex items-baseline gap-2">
            <h3 className="font-semibold">{s.title}</h3>
            {s.subtitle && <span className="text-xs text-muted-foreground">{s.subtitle}</span>}
          </div>
          <TimetableGrid grid={grid} rows={s.rows} show={s.show} editable={editable} onDropClass={onDropClass} onClassClick={onClassClick} selectedKeys={highlight} compact={view === "master"} />
        </section>
      ))}
      {sections.length === 0 && <p className="py-10 text-center text-sm text-muted-foreground">Nothing to show for this view and filter.</p>}
    </div>
  );
}
