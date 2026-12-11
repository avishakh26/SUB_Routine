"use client";

import { ResourceManager, type Field } from "@/components/resource-manager";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

const KINDS = [
  ["faculty_unavailable", "Faculty unavailable", '{"faculty_id": 1, "day": 0, "start": "08:30", "end": "12:00"}'],
  ["batch_no_class_after", "Batch: no class after", '{"batch_id": 1, "time": "15:00"}'],
  ["batch_no_class_before", "Batch: no class before", '{"batch_id": 1, "time": "10:00"}'],
  ["batch_day_off", "Batch: day off", '{"batch_id": 1, "day": 3}'],
  ["pin_course_day", "Course on a given day", '{"course_assignment_id": 1, "day": 2}'],
  ["avoid_course_day", "Course not on a day", '{"course_assignment_id": 1, "day": 2}'],
  ["extra_break", "Extra break", '{"start": "10:30", "end": "11:00", "days": null}'],
  ["room_unavailable", "Room unavailable", '{"room_id": 1, "day": 1}'],
  ["max_daily_hours_batch", "Batch max hours/day", '{"batch_id": 1, "hours": 5}'],
];

const fields: Field[] = [
  { name: "ctype", label: "Rule type", type: "select", required: true, options: KINDS.map(([v, l]) => ({ value: v, label: l })) },
  { name: "description", label: "Description", required: true },
  { name: "params", label: "Parameters", type: "json", required: true, hideInTable: true, help: "Days: 0=Mon … 6=Sun. Times are 24h HH:MM." },
  { name: "is_active", label: "Active", type: "checkbox", help: "Rule is enforced", default: true },
  { name: "source", label: "Source", hideInTable: false, default: "manual" },
];

export default function ConstraintsPage() {
  return (
    <ResourceManager
      title="Rules & Constraints"
      description="Mandatory committee rules enforced by the solver. Most are created by the AI Assistant from plain-English requests."
      resource="constraints"
      fields={fields}
      extra={
        <Alert>
          <AlertTitle>Tip</AlertTitle>
          <AlertDescription>
            Ask the AI Assistant things like “Batch 883 should not have classes after 3 PM”. Parameter examples:{" "}
            {KINDS.map(([v, , ex]) => (
              <span key={v} className="mr-2 inline-block font-mono text-[11px]">
                {v}: {ex}
              </span>
            ))}
          </AlertDescription>
        </Alert>
      }
    />
  );
}
