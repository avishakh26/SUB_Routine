"use client";

import { ResourceManager, type Field } from "@/components/resource-manager";

const fields: Field[] = [
  { name: "code", label: "Batch code", required: true, placeholder: "881" },
  { name: "department_id", label: "Department", type: "select", lookup: "departments", lookupLabel: (r) => r.code, required: true },
  { name: "semester_id", label: "Semester", type: "select", lookup: "semesters" },
  { name: "student_count", label: "Students", type: "number", required: true, step: "1" },
  { name: "notes", label: "Notes", type: "textarea", hideInTable: true },
];

export default function BatchesPage() {
  return <ResourceManager title="Batches" description="Unlimited batches; each must fit in its assigned rooms." resource="batches" fields={fields} />;
}
