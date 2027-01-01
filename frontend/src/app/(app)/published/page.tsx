"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { AlertTriangle, CalendarCheck2, Download, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { api, download } from "@/lib/api";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { whoLabel } from "@/components/timetable-grid";
import type { ClassItem, Room, RoomType, RoutineDetail } from "@/lib/types";
import { RoutineViewer } from "@/components/routine-viewer";
import { useAuth } from "@/components/auth-provider";
import { rememberRoutine } from "@/lib/store";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";

type Published = RoutineDetail & { published_at: string; routine_id: number; version_id: number };

export default function PublishedPage() {
  const [data, setData] = useState<Published | null | undefined>(undefined);
  const [selected, setSelected] = useState<ClassItem | null>(null);
  const [error, setError] = useState("");
  const [rooms, setRooms] = useState<Room[]>([]);
  const [types, setTypes] = useState<RoomType[]>([]);
  const { can } = useAuth();

  useEffect(() => {
    Promise.all([api<Published | null>("/routines/published"), api<Room[]>("/rooms"), api<RoomType[]>("/room-types")])
      .then(([p, r, t]) => {
        setData(p);
        setRooms(r);
        setTypes(t);
      })
      .catch((e) => setError(e.message));
  }, []);

  if (error) return <p role="alert" className="text-destructive">{error}</p>;

  if (data === undefined)
    return (
      <div className="flex items-center justify-center p-10 text-muted-foreground">
        <Loader2 className="mr-2 animate-spin" /> Loading…
      </div>
    );
  if (data === null)
    return (
      <div className="mx-auto max-w-md py-16 text-center text-muted-foreground">
        <CalendarCheck2 className="mx-auto mb-3 size-10" />
        No routine has been published for the current academic session yet.
      </div>
    );

  const dl = (kind: string, view?: string) =>
    download(kind === "pdf" ? `/routines/${data.routine_id}/export/pdf?view=${view}&version_id=${data.version_id}` : `/routines/${data.routine_id}/export/xlsx?version_id=${data.version_id}`, `routine.${kind}`).catch((e) => toast.error(e.message));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Published Routine · {data.routine.academic_session}</h1>
          <p className="text-sm text-muted-foreground">
            {data.routine.name} · v{data.version.version_no} · published {new Date(data.published_at).toLocaleString()} · validated conflict-free
          </p>
        </div>
        <div className="flex flex-wrap gap-2 print:hidden">
          <Button variant="outline" size="sm" onClick={() => dl("pdf", "batch")}>
            <Download /> Batch PDF
          </Button>
          <Button variant="outline" size="sm" onClick={() => dl("pdf", "faculty")}>
            <Download /> Faculty PDF
          </Button>
          <Button variant="outline" size="sm" onClick={() => dl("pdf", "master")}>
            <Download /> Master PDF
          </Button>
          <Button variant="outline" size="sm" onClick={() => dl("xlsx")}>
            <Download /> Excel
          </Button>
        </div>
      </div>
      {data.routine.missing_batches?.length > 0 && (
        <Alert className="border-amber-300 bg-amber-50 print:hidden">
          <AlertTriangle className="text-amber-700" />
          <AlertTitle>Batch {data.routine.missing_batches.map((b) => b.code).join(", ")} is not in the published routine</AlertTitle>
          <AlertDescription>
            <span>
              This routine was published for batch {data.routine.batch_codes.join(", ")} only.
              {can("committee")
                ? " Open it in the Timetable Editor and use “Add missing batches”, or generate a new routine, then publish again."
                : " Ask the routine committee to publish an updated routine."}
            </span>
            {can("committee") && (
              <Link href="/timetable" onClick={() => rememberRoutine(data.routine_id)} className="mt-1 block font-medium text-primary underline">
                Open in Timetable Editor
              </Link>
            )}
          </AlertDescription>
        </Alert>
      )}
      <RoutineViewer detail={data} rooms={rooms} roomTypes={types} onClassClick={setSelected} />
      <Dialog open={!!selected} onOpenChange={(open) => !open && setSelected(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{selected?.course_code} · {selected?.course_name}</DialogTitle>
            <DialogDescription>{selected && whoLabel(selected)} · {selected?.course_type}</DialogDescription>
          </DialogHeader>
          {selected && (
            <div className="space-y-1">
              <p>{selected.day_name} {selected.start_time}–{selected.end_time}</p>
              <p>Room {selected.room_number} · {selected.room_type}</p>
              <p>{selected.faculty_name}</p>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
