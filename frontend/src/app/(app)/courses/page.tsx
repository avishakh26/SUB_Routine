"use client";

import { ResourceManager, type Field } from "@/components/resource-manager";

const fields: Field[] = [
  { name: "code", label: "Code", required: true, placeholder: "CSE 401" },
  { name: "name", label: "Name", required: true },
  { name: "course_type", label: "Type", type: "select", options: [{ value: "Theory", label: "Theory" }, { value: "Lab", label: "Lab" }], required: true, default: "Theory" },
  { name: "credit_hours", label: "Credits", type: "number", default: 3 },
  { name: "weekly_hours", label: "Weekly hours", type: "number", required: true, default: 3, help: "Contact hours per week; must equal frequency × duration." },
  { name: "sessions_per_week", label: "Frequency / week", type: "number", required: true, default: 2, step: "1" },
  { name: "session_minutes", label: "Duration (min)", type: "number", required: true, default: 90, step: "1" },
  { name: "required_room_type_id", label: "Required room type", type: "select", lookup: "room-types", help: "Empty = any ordinary classroom (theory) or any lab (lab)." },
  { name: "department_id", label: "Department", type: "select", lookup: "departments", lookupLabel: (r) => r.code, hideInTable: true },
  { name: "allow_split", label: "Allow split", type: "checkbox", help: "Lab sessions may be split into non-consecutive parts", hideInTable: true },
  { name: "special_instructions", label: "Special instructions", type: "textarea", hideInTable: true },
];

export default function CoursesPage() {
  return <ResourceManager title="Courses" description="Course catalogue. Assign courses to batches and faculty under Course Assignments." resource="courses" fields={fields} />;
}
