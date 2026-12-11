"use client";

import { ResourceManager, type Field } from "@/components/resource-manager";

const fields: Field[] = [
  { name: "batch_id", label: "Batch", type: "select", lookup: "batches", lookupLabel: (r) => r.code, required: true },
  {
    name: "section_ids",
    label: "Sections",
    type: "multiselect",
    lookup: "sections",
    lookupLabel: (r) => `Sec ${r.name} (${r.student_count})`,
    lookupFilter: (r, form) => String(r.batch_id) === String(form.batch_id),
    emptyLabel: "Whole batch",
    render: (row, lk) => {
      const secs = (lk.sections ?? []).filter((s) => s.batch_id === row.batch_id);
      const picked = (row.section_ids ?? []) as number[];
      if (!picked.length) return secs.length ? `All sections merged (${secs.map((s) => s.name).join("+")})` : <span className="text-muted-foreground">Whole batch</span>;
      const names = secs.filter((s) => picked.includes(s.id)).map((s) => s.name);
      return names.length > 1 ? `Merged: Sec ${names.join("+")}` : `Sec ${names[0] ?? "?"}`;
    },
    help: "None picked = the whole batch together. One = that section only. Several = those sections merged into one class (one room, one time).",
  },
  { name: "course_id", label: "Course", type: "select", lookup: "courses", lookupLabel: (r) => `${r.code} · ${r.name}`, required: true },
  { name: "faculty_id", label: "Faculty", type: "select", lookup: "faculty", lookupLabel: (r) => `${r.name} (${r.code})`, required: true },
  { name: "sessions_per_week", label: "Frequency override", type: "number", nullable: true, step: "1" },
  { name: "session_minutes", label: "Duration override (min)", type: "number", nullable: true, step: "1" },
  { name: "preferred_days", label: "Preferred days", type: "days", nullable: true },
  { name: "preferred_start", label: "Preferred from", type: "time" },
  { name: "preferred_end", label: "Preferred until", type: "time" },
];

export default function AssignmentsPage() {
  return (
    <ResourceManager
      title="Course Assignments"
      description="Which faculty teaches which course to which batch or section — the units the solver schedules. To teach sections separately, add one assignment per section."
      resource="course-assignments"
      fields={fields}
    />
  );
}
