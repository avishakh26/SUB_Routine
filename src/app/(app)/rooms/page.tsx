"use client";

import { ResourceManager, type Field } from "@/components/resource-manager";
import { DAY_NAMES } from "@/lib/types";

const roomFields: Field[] = [
  { name: "number", label: "Room / Lab No.", required: true, placeholder: "401" },
  { name: "name", label: "Name", required: true, placeholder: "CSE Lab A" },
  { name: "room_type_id", label: "Room type", type: "select", lookup: "room-types", required: true },
  { name: "capacity", label: "Capacity", type: "number", required: true, step: "1" },
  { name: "building", label: "Building" },
  { name: "department_id", label: "Department", type: "select", lookup: "departments", hideInTable: true },
  { name: "available_days", label: "Available days", type: "days", nullable: true, help: "Leave as 'all days' to follow the university working days." },
  { name: "is_active", label: "Active", type: "checkbox", help: "Room can be scheduled", default: true },
];

const maintFields: Field[] = [
  { name: "room_id", label: "Room", type: "select", lookup: "rooms", lookupLabel: (r) => `${r.number} · ${r.name}`, required: true },
  { name: "day", label: "Day", type: "select", options: DAY_NAMES.map((d, i) => ({ value: i, label: d })), required: true },
  { name: "start_time", label: "From", type: "time", required: true },
  { name: "end_time", label: "To", type: "time", required: true },
  { name: "kind", label: "Kind", type: "select", options: [{ value: "maintenance", label: "Maintenance" }, { value: "unavailable", label: "Unavailable" }], required: true, default: "maintenance" },
  { name: "reason", label: "Reason" },
];

const typeFields: Field[] = [
  { name: "name", label: "Type name", required: true, placeholder: "Computer Lab" },
  { name: "is_lab", label: "Laboratory", type: "checkbox", help: "This type is a laboratory (lab courses only)" },
];

export default function RoomsPage() {
  return (
    <div className="space-y-10">
      <ResourceManager title="Rooms & Laboratories" description="Classrooms and labs are strictly typed: lab courses can only use rooms of their required lab type." resource="rooms" fields={roomFields} />
      <ResourceManager title="Maintenance windows" description="Times when a room or lab cannot be used." resource="room-availability" fields={maintFields} />
      <ResourceManager title="Room types" resource="room-types" fields={typeFields} />
    </div>
  );
}
