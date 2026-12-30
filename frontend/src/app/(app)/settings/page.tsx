"use client";

import { ResourceManager, type Field } from "@/components/resource-manager";
import { useAuth } from "@/components/auth-provider";

const sessionFields: Field[] = [
  { name: "name", label: "Name", required: true, placeholder: "Fall 2026" },
  { name: "is_current", label: "Current", type: "checkbox", help: "This is the active academic session" },
  { name: "working_days", label: "Working days", type: "days", required: true },
  { name: "day_start", label: "Opens", type: "time", required: true },
  { name: "day_end", label: "Closes", type: "time", required: true },
  { name: "slot_minutes", label: "Slot (min)", type: "number", required: true, default: 30 },
  {
    name: "breaks",
    label: "Breaks",
    type: "json",
    default: [],
    help: 'Lunch/prayer breaks, e.g. [{"label":"Lunch & Prayer","start":"13:00","end":"14:00","days":null}]',
    render: (r) => (r.breaks ?? []).map((b: { label: string; start: string; end: string }) => `${b.label} ${b.start}-${b.end}`).join(", "),
  },
  { name: "max_continuous_minutes", label: "Max classes in a row (min)", type: "number", default: 180, hideInTable: true },
  { name: "min_rest_minutes", label: "Break after that (min, 0 = off)", type: "number", default: 90, hideInTable: true },
];

const deptFields: Field[] = [
  { name: "code", label: "Code", required: true },
  { name: "name", label: "Name", required: true },
];
const semFields: Field[] = [
  { name: "academic_session_id", label: "Academic session", type: "select", lookup: "academic-sessions", required: true },
  { name: "name", label: "Name", required: true },
  { name: "level", label: "Level", type: "number", default: 1 },
];
const userFields: Field[] = [
  { name: "email", label: "Email", required: true },
  { name: "full_name", label: "Full name", required: true },
  {
    name: "role",
    label: "Role",
    type: "select",
    required: true,
    default: "viewer",
    options: [
      { value: "admin", label: "Admin" },
      { value: "committee", label: "Committee member" },
      { value: "viewer", label: "Viewer (faculty/students)" },
    ],
  },
  { name: "department_id", label: "Department", type: "select", lookup: "departments", lookupLabel: (r) => r.code },
  { name: "is_active", label: "Active", type: "checkbox", help: "Account enabled", default: true },
  { name: "password", label: "Password", type: "password", hideInTable: true, help: "Min 8 characters. Leave empty to keep unchanged." },
];

export default function SettingsPage() {
  const { can } = useAuth();
  return (
    <div className="space-y-10">
      <ResourceManager title="Academic sessions" description="University opening hours, working days and breaks used by the solver." resource="academic-sessions" fields={sessionFields} writeRole="admin" />
      <ResourceManager title="Semesters" resource="semesters" fields={semFields} />
      <ResourceManager title="Departments" resource="departments" fields={deptFields} writeRole="admin" />
      {can("admin") && <ResourceManager title="Users" description="Role-based access: admins publish, committee members schedule, viewers read." resource="users" fields={userFields} writeRole="admin" />}
    </div>
  );
}
