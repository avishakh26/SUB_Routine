"use client";

import { useEffect, useState } from "react";
import { CalendarCheck2, Download, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { api, download } from "@/lib/api";
import type { Room, RoomType, RoutineDetail } from "@/lib/types";
import { RoutineViewer } from "@/components/routine-viewer";
import { Button } from "@/components/ui/button";

type Published = RoutineDetail & { published_at: string; routine_id: number; version_id: number };

export default function PublishedPage() {
  const [data, setData] = useState<Published | null | undefined>(undefined);
  const [rooms, setRooms] = useState<Room[]>([]);
  const [types, setTypes] = useState<RoomType[]>([]);

  useEffect(() => {
    Promise.all([api<Published | null>("/routines/published"), api<Room[]>("/rooms"), api<RoomType[]>("/room-types")])
      .then(([p, r, t]) => {
        setData(p);
        setRooms(r);
        setTypes(t);
      })
      .catch((e) => toast.error(e.message));
  }, []);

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
        <div className="flex gap-2 print:hidden">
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
      <RoutineViewer detail={data} rooms={rooms} roomTypes={types} />
    </div>
  );
}
