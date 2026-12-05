"use client";

import { ResourceManager, type Field } from "@/components/resource-manager";

const fields: Field[] = [
  { name: "batch_id", label: "Batch", type: "select", lookup: "batches", lookupLabel: (r) => r.code, required: true },
  { name: "course_id", label: "Course", type: "select", lookup: "courses", lookupLabel: (r) => `${r.code} · ${r.name}`, required: true },
  { name: "faculty_id", label: "Faculty", type: "select", lookup: "faculty", lookupLabel: (r) => `${r.name} (${r.code})`, required: true },
  { name: "sessions_per_week", label: "Frequency override", type: "number", nullable: true, step: "1" },
  { name: "session_minutes", label: "Duration override (min)", type: "number", nullable: true, step: "1" },
  { name: "preferred_days", label: "Preferred days", type: "days", nullable: true },
  { name: "preferred_start", label: "Preferred from", type: "time" },
  { name: "preferred_end", label: "Preferred until", type: "time" },
];

export default function AssignmentsPage() {
  return <ResourceManager title="Course Assignments" description="Which faculty teaches which course to which batch — the units the solver schedules." resource="course-assignments" fields={fields} />;
}
