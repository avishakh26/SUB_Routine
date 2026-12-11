export type Role = "admin" | "committee" | "viewer";

export interface User {
  id: number;
  email: string;
  full_name: string;
  role: Role;
  department_id: number | null;
  is_active: boolean;
}

export interface Conflict {
  type: string;
  title: string;
  message: string;
  day: number | null;
  start: string | null;
  end: string | null;
  classes: string[];
  batch_ids: number[];
  faculty_ids: number[];
  room_ids: number[];
  severity: string;
}

export interface Metrics {
  total_conflicts: number;
  conflict_types: Record<string, number>;
  classes_scheduled: number;
  sessions_required: number;
  unscheduled: string[];
  room_utilization: number;
  room_utilization_used_rooms: number;
  rooms_used: number;
  rooms_total: number;
  room_hours: Record<string, number>;
  avg_student_idle_hours_per_week: number;
  student_idle_by_batch: Record<string, number>;
  faculty_idle_hours_total: number;
  faculty_workload: Record<string, number>;
  faculty_workload_stdev: number;
  faculty_max_daily_hours: number;
  daily_distribution: Record<string, number>;
  daily_balance_stdev: number;
  preference_satisfaction: number;
}

export interface RoutineSummary {
  routine_id: number;
  name: string;
  strategy: string;
  strategy_label: string;
  strategy_description: string;
  version_id: number;
  version_no: number;
  is_valid: boolean;
  conflict_free: boolean;
  metrics: Metrics;
  conflicts: Conflict[];
  status?: string;
  created_at?: string;
  versions?: number;
  run_key?: string;
  batch_ids?: number[];
  batch_codes?: string[];
}

export interface Diagnostics {
  summary: string;
  issues: { code: string; bottleneck: string; fixes: string[] }[];
  core: string[];
}

export interface GenerateResult {
  run_key: string | null;
  options: RoutineSummary[];
  feasible: boolean;
  diagnostics: Diagnostics | null;
}

export interface GridInfo {
  working_days: number[];
  day_names: Record<string, string>;
  day_short: Record<string, string>;
  slot_minutes: number;
  slots: { index: number; start: string; end: string }[];
  breaks: Record<string, number[]>;
  break_labels: Record<string, string>;
}

export interface ClassItem {
  id: number;
  key: string;
  course_assignment_id: number;
  session_index: number;
  day: number;
  day_name: string;
  start_slot: number;
  num_slots: number;
  start_time: string;
  end_time: string;
  course_code: string;
  course_name: string;
  course_type: "Theory" | "Lab";
  batch_id: number;
  batch_code: string;
  /** sections attending ([] when the batch has no sections) */
  section_ids: number[];
  /** "" = whole batch, "A" = one section, "A+B" = merged sections */
  section_label: string;
  is_merged: boolean;
  student_count: number;
  semester: string;
  department: string;
  faculty_id: number;
  faculty_name: string;
  faculty_code: string;
  room_id: number;
  room_number: string;
  room_name: string;
  room_type: string;
  is_lab_room: boolean;
  locked: boolean;
  conflicts: string[];
}

export interface VersionMeta {
  id: number;
  version_no: number;
  note: string | null;
  solver_status: string;
  is_valid: boolean;
  created_at: string | null;
  conflict_count: number;
}

export interface RoutineDetail {
  routine: {
    id: number;
    name: string;
    strategy: string;
    strategy_label: string;
    status: string;
    run_key: string;
    batch_ids: number[];
    batch_codes: string[];
    batches: { id: number; code: string; student_count: number; sections: { id: number; name: string; student_count: number }[] }[];
    /** batches with course assignments that this routine does not include */
    missing_batches: { id: number; code: string }[];
    created_at: string | null;
    academic_session: string;
  };
  version: VersionMeta & { metrics: Metrics; conflicts: Conflict[]; unscheduled: string[] };
  is_published_version: boolean;
  versions: VersionMeta[];
  grid: GridInfo;
  classes: ClassItem[];
}

export interface Suggestion {
  day: number;
  day_name: string;
  start_slot: number;
  start_time: string;
  end_time: string;
  room_id: number;
  room_number: string;
  score: number;
}

export interface PreviewResult {
  valid: boolean;
  conflicts: Conflict[];
  all_conflicts: number;
  suggestions: Suggestion[];
}

export interface Room {
  id: number;
  number: string;
  name: string;
  building: string | null;
  capacity: number;
  room_type_id: number;
  department_id: number | null;
  available_days: number[] | null;
  is_active: boolean;
}
export interface RoomType {
  id: number;
  name: string;
  is_lab: boolean;
}
export interface Batch {
  id: number;
  code: string;
  department_id: number;
  semester_id: number | null;
  student_count: number;
  notes: string | null;
}
export interface Faculty {
  id: number;
  code: string;
  name: string;
  department_id: number | null;
  max_hours_per_day: number;
  max_hours_per_week: number;
  preferences: { days?: number[]; start?: string; end?: string };
}
export interface Department {
  id: number;
  code: string;
  name: string;
}
export interface Semester {
  id: number;
  academic_session_id: number;
  name: string;
  level: number;
}

export const DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
export const DAY_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
