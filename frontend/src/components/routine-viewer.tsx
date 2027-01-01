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

  /** Student groups: every section of a batch with sections, otherwise the batch itself.
   *  A merged or whole-batch class belongs to every section that attends it. */
  const groups = useMemo(() => {
    const list = detail.routine.batches?.length
      ? detail.routine.batches
      : options.batches.map((b) => ({ id: b.batch_id, code: b.batch_code, student_count: b.student_count, sections: [] }));
    return list.flatMap((b) => {
      const c0 = classes.find((c) => c.batch_id === b.id);
      const info = { batchId: b.id, semester: c0?.semester ?? "", sectioned: b.sections.length > 0 };
      const sub = [c0?.department, c0?.semester].filter(Boolean).join(" · ");
      if (!b.sections.length)
        return [{ ...info, key: `b${b.id}`, short: b.code, title: `Batch ${b.code}`, subtitle: [sub, `${b.student_count} students`].filter(Boolean).join(" · "), has: (c: ClassItem) => c.batch_id === b.id }];
      return b.sections.map((s) => ({
        ...info,
        key: `b${b.id}s${s.id}`,
        short: `${b.code} ${s.name}`,
        title: `Batch ${b.code} – Section ${s.name}`,
        subtitle: [sub, `${s.student_count} students`].filter(Boolean).join(" · "),
        has: (c: ClassItem) => c.batch_id === b.id && (c.section_ids ?? []).includes(s.id),
      }));
    });
  }, [detail.routine.batches, options.batches, classes]);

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
      // one timetable per student group: each section, or the whole batch when it has none
      for (const g of groups) {
        if ((fBatch && String(g.batchId) !== fBatch) || (fSem && g.semester !== fSem)) continue;
        const items = filtered.filter(g.has);
        if (!items.length && (fFaculty || fRoom || fSem)) continue;
        out.push({ key: g.key, title: g.title, subtitle: g.subtitle, rows: dayRows(items, g.key), show: { faculty: true, room: true, merged: g.sectioned } });
      }
    } else if (view === "master") {
      const rows: GridRow[] = [];
      for (const d of days)
        for (const g of groups) {
          if ((fBatch && String(g.batchId) !== fBatch) || (fSem && g.semester !== fSem)) continue;
          rows.push({ key: `m${d}-${g.key}`, label: `${grid.day_short[String(d)]} · ${g.short}`, sublabel: g.semester, day: d, classes: filtered.filter((c) => c.day === d && g.has(c)) });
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
  }, [view, filtered, days, options, groups, rooms, typeById, fBatch, fFaculty, fRoom, fSem]);

  const anyFilter = fBatch || fFaculty || fRoom || fDay || fSem;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs className="min-w-0 max-w-full print:hidden" value={view} onValueChange={(v) => setView(v as ViewMode)}>
          <TabsList aria-label="Timetable view" className="max-w-full flex-wrap gap-1 p-1 group-data-horizontal/tabs:h-auto">
            {(Object.keys(VIEW_LABELS) as ViewMode[]).map((v) => (
              <TabsTrigger className="h-auto min-h-10 px-3" key={v} value={v}>
                {VIEW_LABELS[v]}
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
        <Legend />
      </div>
      <div className="grid grid-cols-2 items-center gap-3 rounded-xl border bg-background p-3 max-sm:[&>select]:w-full sm:flex sm:flex-wrap sm:p-4 print:hidden">
        <Filter className="ml-1 size-4 text-muted-foreground max-sm:hidden" />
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
            className="px-2 text-xs text-primary underline"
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
        <section key={s.key} className="space-y-3 break-inside-avoid">
          <div className="flex flex-wrap items-baseline gap-x-2">
            <h3 className="text-lg font-semibold">{s.title}</h3>
            {s.subtitle && <span className="text-xs text-muted-foreground">{s.subtitle}</span>}
          </div>
          <TimetableGrid grid={grid} rows={s.rows} show={s.show} editable={editable} onDropClass={onDropClass} onClassClick={onClassClick} selectedKeys={highlight} compact={view === "master"} />
        </section>
      ))}
      {sections.length === 0 && <p className="py-10 text-center text-sm text-muted-foreground">Nothing to show for this view and filter.</p>}
    </div>
  );
}
