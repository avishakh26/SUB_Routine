"use client";

import { useState } from "react";
import { ResourceManager, type Field } from "@/components/resource-manager";

const fields: Field[] = [
  { name: "code", label: "Batch code", required: true, placeholder: "87" },
  { name: "department_id", label: "Department", type: "select", lookup: "departments", lookupLabel: (r) => r.code, required: true },
  { name: "semester_id", label: "Semester", type: "select", lookup: "semesters" },
  {
    name: "student_count",
    label: "Students",
    type: "number",
    required: true,
    step: "1",
    help: "For a batch with sections this is set automatically to the sections' total.",
  },
  {
    name: "sections",
    label: "Sections",
    hideInForm: true,
    render: (r, lk) => {
      const mine = (lk.sections ?? []).filter((s) => s.batch_id === r.id);
      return mine.length ? mine.map((s) => `${s.name} (${s.student_count})`).join(", ") : <span className="text-muted-foreground">No sections</span>;
    },
    lookup: "sections",
  },
  { name: "notes", label: "Notes", type: "textarea", hideInTable: true },
];

const sectionFields: Field[] = [
  { name: "batch_id", label: "Batch", type: "select", lookup: "batches", lookupLabel: (r) => r.code, required: true },
  { name: "name", label: "Section", required: true, placeholder: "A" },
  { name: "student_count", label: "Students", type: "number", required: true, step: "1" },
];

export default function BatchesPage() {
  // sections change batch totals, and new batches must appear in the section form
  const [batchTick, setBatchTick] = useState(0);
  const [sectionTick, setSectionTick] = useState(0);
  return (
    <div className="space-y-10">
      <ResourceManager title="Batches" description="Unlimited batches; each must fit in its assigned rooms." resource="batches" fields={fields} refreshKey={batchTick} onChanged={() => setSectionTick((t) => t + 1)} />
      <ResourceManager
        title="Sections"
        description="Split a batch into sections (A, B, …) with their own student counts. Under Course Assignments, teach a course to one section, to several sections merged together, or to the whole batch."
        resource="sections"
        fields={sectionFields}
        refreshKey={sectionTick}
        onChanged={() => setBatchTick((t) => t + 1)}
      />
    </div>
  );
}
