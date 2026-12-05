"use client";

import { ResourceManager, type Field } from "@/components/resource-manager";
import { DAY_NAMES } from "@/lib/types";

const fields: Field[] = [
  { name: "code", label: "ID / Initials", required: true },
  { name: "name", label: "Name", required: true },
  { name: "department_id", label: "Department", type: "select", lookup: "departments", lookupLabel: (r) => r.code },
  { name: "email", label: "Email", hideInTable: true },
  { name: "max_hours_per_day", label: "Max h/day", type: "number", required: true, default: 6 },
  { name: "max_hours_per_week", label: "Max h/week", type: "number", required: true, default: 18 },
  { name: "preferences", label: "Preferences", type: "json", default: {}, help: 'Soft preferences, e.g. {"days":[6,0], "start":"09:00", "end":"13:00"} (0=Mon … 6=Sun)' },
  { name: "special_restrictions", label: "Special restrictions", type: "textarea", hideInTable: true },
];

const availFields: Field[] = [
  { name: "faculty_id", label: "Faculty", type: "select", lookup: "faculty", lookupLabel: (r) => r.name, required: true },
  { name: "day", label: "Day", type: "select", options: DAY_NAMES.map((d, i) => ({ value: i, label: d })), required: true },
  { name: "start_time", label: "From", type: "time", required: true },
  { name: "end_time", label: "To", type: "time", required: true },
  {
    name: "kind",
    label: "Kind",
    type: "select",
    required: true,
    default: "unavailable",
    options: [
      { value: "unavailable", label: "Unavailable (blocked)" },
      { value: "available", label: "Available (only these windows)" },
    ],
  },
  { name: "reason", label: "Reason" },
];

export default function FacultyPage() {
  return (
    <div className="space-y-10">
      <ResourceManager title="Faculty" description="Teaching caps are hard limits; preferences are optimised softly." resource="faculty" fields={fields} />
      <ResourceManager
        title="Faculty availability"
        description="If a faculty member has any 'Available' windows they can only teach inside them; 'Unavailable' windows always block."
        resource="faculty-availability"
        fields={availFields}
      />
    </div>
  );
}
