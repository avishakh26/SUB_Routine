"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileJson,
  FileSpreadsheet,
  History,
  Loader2,
  Printer,
  RefreshCw,
  Send,
  ShieldCheck,
  Upload,
  Wand2,
} from "lucide-react";
import { toast } from "sonner";
import { api, download, upload } from "@/lib/api";
import type { ClassItem, Conflict, Faculty, PreviewResult, Room, RoomType, RoutineDetail, RoutineSummary, Suggestion } from "@/lib/types";
import { useAuth } from "@/components/auth-provider";
import { RoutineViewer } from "@/components/routine-viewer";
import type { GridRow } from "@/components/timetable-grid";
import { NativeSelect } from "@/components/native-select";
import { Badge } from "@/components/ui/badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Label } from "@/components/ui/label";
import { MetricsPanel } from "@/components/metrics";

import { ROUTINE_KEY } from "@/lib/store";

type Pending = { cls: ClassItem; day: number; start_slot: number; room_id?: number; faculty_id?: number; result: PreviewResult };

export default function TimetablePage() {
  const { can } = useAuth();
  const [routines, setRoutines] = useState<RoutineSummary[]>([]);
  const [loadError, setLoadError] = useState("");
  const [initialized, setInitialized] = useState(false);
  const [rid, setRid] = useState<number | null>(null);
  const [versionId, setVersionId] = useState<number | null>(null);
  const [detail, setDetail] = useState<RoutineDetail | null>(null);
  const [rooms, setRooms] = useState<Room[]>([]);
  const [types, setTypes] = useState<RoomType[]>([]);
  const [faculty, setFaculty] = useState<Faculty[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [edit, setEdit] = useState<ClassItem | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [highlight, setHighlight] = useState<Set<string>>(new Set());
  const fileRef = useRef<HTMLInputElement>(null);

  const editable = can("committee") && detail !== null && versionId === null;

  function selectVersion(id: number | null) {
    if (id === versionId) return;
    setLoadError("");
    setDetail(null);
    setVersionId(id);
  }

  useEffect(() => {
    Promise.all([api<RoutineSummary[]>("/routines"), api<Room[]>("/rooms"), api<RoomType[]>("/room-types"), api<Faculty[]>("/faculty")])
      .then(([rs, r, t, f]) => {
        setInitialized(true);
        setRoutines(rs);
        setRooms(r);
        setTypes(t);
        setFaculty(f);
        const saved = Number(localStorage.getItem(ROUTINE_KEY));
        setRid(rs.find((x) => x.routine_id === saved)?.routine_id ?? rs[0]?.routine_id ?? null);
      })
      .catch((e) => setLoadError(e.message));
  }, []);

  const fetchDetail = useCallback(() => api<RoutineDetail>(`/routines/${rid}${versionId ? `?version_id=${versionId}` : ""}`), [rid, versionId]);
  const load = useCallback(async () => {
    if (rid) setDetail(await fetchDetail());
  }, [rid, fetchDetail]);

  useEffect(() => {
    if (!rid) return;
    localStorage.setItem(ROUTINE_KEY, String(rid));
    let alive = true;
    fetchDetail()
      .then((d) => alive && setDetail(d))
      .catch((e) => { if (alive) setLoadError(e.message); });
    return () => {
      alive = false;
    };
  }, [rid, fetchDetail]);

  async function refreshList() {
    setRoutines(await api<RoutineSummary[]>("/routines"));
  }

  async function run(label: string, fn: () => Promise<void>) {
    setBusy(label);
    try {
      return await fn();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  // ------------------------------------------------------------------ editing
  async function previewMove(cls: ClassItem, day: number, start_slot: number, room_id?: number, faculty_id?: number) {
    const result = await api<PreviewResult>(`/routines/${rid}/preview-edit`, { method: "POST", json: { class_id: cls.id, day, start_slot, room_id, faculty_id } });
    return result;
  }

  async function applyMove(cls: ClassItem, body: { day?: number; start_slot?: number; room_id?: number; faculty_id?: number }, force = false) {
    const res = await api<RoutineSummary>(`/routines/${rid}/edit`, { method: "POST", json: { class_id: cls.id, ...body, force } });
    setVersionId(null);
    await load();
    await refreshList();
    if (res.is_valid) toast.success(`Saved as v${res.version_no} — conflict-free`);
    else toast.warning(`Saved as v${res.version_no} with ${res.conflicts.length} conflict(s) — cannot be published until resolved`);
  }

  async function onDrop(classId: number, day: number, slot: number, row: GridRow) {
    if (!editable || busy || !detail) return;
    const cls = detail.classes.find((c) => c.id === classId);
    if (!cls) return;
    if (cls.day === day && cls.start_slot === slot && (!row.roomId || row.roomId === cls.room_id)) return;
    await run("Validating move…", async () => {
      const room_id = row.roomId && row.roomId !== cls.room_id ? row.roomId : undefined;
      const result = await previewMove(cls, day, slot, room_id);
      if (result.valid) await applyMove(cls, { day, start_slot: slot, room_id });
      else setPending({ cls, day, start_slot: slot, room_id, result });
    });
  }

  async function applySuggestion(cls: ClassItem, s: Suggestion) {
    setPending(null);
    setEdit(null);
    await run("Applying…", () => applyMove(cls, { day: s.day, start_slot: s.start_slot, room_id: s.room_id }));
  }

  async function regenerate(mode: "partial" | "full", addMissing = false) {
    if (!detail) return;
    const batches = addMissing ? detail.routine.missing_batches : [];
    await run(addMissing ? "Adding batches…" : "Regenerating…", async () => {
      const out = await api<{ ok: boolean; mode?: string; moved?: number; diagnostics?: { summary: string } }>(
        `/routines/${rid}/regenerate`,
        { method: "POST", json: { mode, add_batch_ids: addMissing ? batches.map((b) => b.id) : undefined } },
      );
      if (!out.ok) {
        toast.error(out.diagnostics?.summary ?? "Regeneration impossible");
        return;
      }
      toast.success(addMissing
        ? `Added batch ${batches.map((b) => b.code).join(", ")} to this routine`
        : `Regenerated (${out.mode}); ${out.moved} class(es) moved`);
      await load();
      await refreshList();
    });
  }

  async function validate() {
    await run("Validating…", async () => {
      const s = await api<RoutineSummary>(`/routines/${rid}/validate`, { method: "POST" });
      if (s.is_valid) toast.success("All mandatory constraints satisfied against current data");
      else toast.error(`${s.conflicts.length} conflict(s) found against current data`);
      await load();
    });
  }

  async function publish() {
    if (!confirm("Publish this version to students and faculty? It will replace the currently published routine.")) return;
    await run("Publishing…", async () => {
      try {
        await api(`/routines/${rid}/publish`, { method: "POST", json: {} });
        toast.success("Routine published");
      } finally {
        await load();
        await refreshList();
      }
    });
  }

  async function restore(vid: number) {
    await run("Restoring…", async () => {
      await api(`/routines/${rid}/versions/${vid}/restore`, { method: "POST" });
      selectVersion(null);
      toast.success("Version restored as a new version");
      await refreshList();
    });
  }

  async function importFile(f: File) {
    if (fileRef.current) fileRef.current.value = "";
    await run("Importing…", async () => {
      const res = await upload<{ routine: RoutineSummary; imported: number; errors: string[] }>("/routines/import", f);
      toast.success(`Imported ${res.imported} classes${res.errors.length ? `, ${res.errors.length} skipped` : ""}`);
      await refreshList();
      setVersionId(null);
      setDetail(null);
      setLoadError("");
      setRid(res.routine.routine_id);
    });
  }

  function exportFile(kind: string, view?: string) {
    const vq = versionId ? `version_id=${versionId}` : "";
    const path = kind === "pdf" ? `/routines/${rid}/export/pdf?view=${view}&${vq}` : `/routines/${rid}/export/${kind}?${vq}`;
    run("Exporting…", () => download(path, `routine.${kind}`));
  }

  const conflicts = detail?.version.conflicts ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3 print:hidden">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Timetable Editor</h1>
          <p className="text-sm text-muted-foreground">{can("committee") && versionId === null ? "Select a class to edit it or drag it to a free period." : "Select a class to view its details."}</p>
        </div>
        <div className="flex max-w-full flex-wrap items-center gap-2">
          <NativeSelect disabled={!!busy || !routines.length} className="w-80" value={rid ?? ""} onChange={(e) => { setDetail(null); setLoadError(""); setVersionId(null); setRid(Number(e.target.value)); }} aria-label="Routine">
            {routines.length === 0 && <option value="">{initialized ? "No routines yet" : "Loading routines…"}</option>}
            {routines.map((r) => (
              <option key={r.routine_id} value={r.routine_id}>
                #{r.routine_id} {r.name}{r.batch_codes?.length ? ` · batches ${r.batch_codes.join(", ")}` : ""} {r.status === "published" ? "· PUBLISHED" : ""}
              </option>
            ))}
          </NativeSelect>
          {detail && (
            <NativeSelect disabled={!!busy} className="w-28" value={versionId ?? detail.versions[0]?.id} onChange={(e) => selectVersion(Number(e.target.value) === detail.versions[0]?.id ? null : Number(e.target.value))} aria-label="Version">
              {detail.versions.map((v) => (
                <option key={v.id} value={v.id}>
                  v{v.version_no} {v.is_valid ? "✓" : "⚠"}
                </option>
              ))}
            </NativeSelect>
          )}
        </div>
      </div>

      {loadError ? <p role="alert" className="text-destructive">{loadError}</p> : rid && !detail ? (
        <p role="status" className="text-muted-foreground">Loading timetable…</p>
      ) : null}
      {detail && (
        <>
          {editable && detail.routine.missing_batches?.length > 0 && (
            <Alert className="border-amber-300 bg-amber-50 print:hidden">
              <AlertTriangle className="text-amber-700" />
              <AlertTitle>
                This routine does not include batch {detail.routine.missing_batches.map((b) => b.code).join(", ")}
              </AlertTitle>
              <AlertDescription className="flex flex-wrap items-center gap-3">
                <span>
                  It was generated for batch {detail.routine.batch_codes.join(", ")}. Add the missing batches here (existing classes stay where they are), or generate a new routine under Generate &amp; Compare.
                </span>
                <Button size="sm" onClick={() => regenerate("partial", true)} disabled={!!busy}>
                  Add missing batches
                </Button>
              </AlertDescription>
            </Alert>
          )}
          <div className="flex flex-wrap items-center gap-2 print:hidden">
            {detail.version.is_valid ? (
              <Badge className="bg-emerald-600"><CheckCircle2 /> Conflict-free</Badge>
            ) : (
              <Badge variant="destructive"><AlertTriangle /> {conflicts.length} conflict(s)</Badge>
            )}
            {detail.routine.status === "published" && !detail.is_published_version && <Badge variant="outline">A different version is published</Badge>}
            {detail.is_published_version && <Badge className="bg-primary">This version is published</Badge>}
            <Badge variant="outline">{detail.routine.strategy_label}</Badge>
            <span className="text-xs text-muted-foreground">v{detail.version.version_no}: {detail.version.note}</span>
            <div className="ml-auto flex flex-wrap gap-3">
              {busy && (
                <span className="flex items-center text-sm text-muted-foreground">
                  <Loader2 className="mr-1 size-4 animate-spin" /> {busy}
                </span>
              )}
              <Button variant="outline" size="sm" onClick={validate} disabled={!!busy || versionId !== null}>
                <ShieldCheck /> Validate
              </Button>
              {editable && (
                <DropdownMenu>
                  <DropdownMenuTrigger render={<Button variant="outline" size="sm" disabled={!!busy} />}>
                    <RefreshCw /> Regenerate
                  </DropdownMenuTrigger>
                  <DropdownMenuContent>
                    <DropdownMenuItem onClick={() => regenerate("partial")}>Partial — only re-place conflicting/affected classes</DropdownMenuItem>
                    <DropdownMenuItem onClick={() => regenerate("full")}>Full — re-optimise everything</DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              )}
              <DropdownMenu>
                <DropdownMenuTrigger render={<Button variant="outline" size="sm" disabled={!!busy} />}>
                  <Download /> Export
                </DropdownMenuTrigger>
                <DropdownMenuContent>
                  <DropdownMenuGroup>
                    <DropdownMenuLabel>Branded PDF</DropdownMenuLabel>
                    <DropdownMenuItem onClick={() => exportFile("pdf", "batch")}>Batch-wise PDF</DropdownMenuItem>
                    <DropdownMenuItem onClick={() => exportFile("pdf", "master")}>Master PDF</DropdownMenuItem>
                    <DropdownMenuItem onClick={() => exportFile("pdf", "faculty")}>Faculty-wise PDF</DropdownMenuItem>
                    <DropdownMenuItem onClick={() => exportFile("pdf", "room")}>Room-wise PDF</DropdownMenuItem>
                  </DropdownMenuGroup>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem onClick={() => exportFile("xlsx")}>
                    <FileSpreadsheet /> Excel workbook (.xlsx)
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => exportFile("json")}>
                    <FileJson /> Routine data (.json)
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem onClick={() => window.print()}>
                    <Printer /> Print current view
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
              {can("committee") && (
                <>
                  <input ref={fileRef} type="file" accept=".json,.xlsx" className="hidden" onChange={(e) => e.target.files?.[0] && importFile(e.target.files[0])} />
                  <Button variant="outline" size="sm" onClick={() => fileRef.current?.click()} disabled={!!busy}>
                    <Upload /> Import
                  </Button>
                </>
              )}
              {can("admin") && (
                <Button size="sm" onClick={publish} disabled={!!busy || !detail.version.is_valid || versionId !== null} title={detail.version.is_valid ? "Publish" : "Resolve all conflicts first"}>
                  <Send /> Publish
                </Button>
              )}
            </div>
          </div>

          {!editable && versionId !== null && (
            <div className="flex flex-wrap items-center gap-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm print:hidden">
              <History className="size-4" /> You are viewing an older version (read-only).
              {can("committee") && (
                <Button size="sm" variant="outline" disabled={!!busy} onClick={() => restore(versionId)}>
                  Restore as latest
                </Button>
              )}
              <Button size="sm" variant="ghost" disabled={!!busy} onClick={() => selectVersion(null)}>
                Back to latest
              </Button>
            </div>
          )}

          <div className="hidden print:block">
            <h2 className="text-lg font-bold">{detail.routine.name}</h2>
            <p className="text-sm">
              {detail.routine.academic_session} · v{detail.version.version_no} · {detail.version.is_valid ? "Validated conflict-free" : "DRAFT"}
            </p>
          </div>

          <div className="grid grid-cols-1 gap-6 2xl:grid-cols-[minmax(0,1fr)_340px]">
            <div className="min-w-0">
              <RoutineViewer key={rid} detail={detail} rooms={rooms} roomTypes={types} editable={editable && !busy} onDropClass={onDrop} onClassClick={(c) => !busy && setEdit(c)} highlight={highlight} />
            </div>
            <div className="grid min-w-0 grid-cols-1 items-start gap-6 md:grid-cols-2 2xl:grid-cols-1 print:hidden">
              <ConflictPanel conflicts={conflicts} onHover={(c) => setHighlight(new Set(c?.classes ?? []))} />
              <MetricsPanel metrics={detail.version.metrics} />
              <Card>
                <CardHeader className="pb-2">
                  <CardTitle className="flex items-center gap-2 text-sm">
                    <History className="size-4" /> Versions
                  </CardTitle>
                </CardHeader>
                <CardContent className="max-h-72 space-y-3 overflow-y-auto text-sm">
                  {detail.versions.map((v) => (
                    <button key={v.id} className={`block w-full rounded-md border p-2 text-left hover:bg-muted ${detail.version.id === v.id ? "border-primary" : ""}`} disabled={!!busy} onClick={() => selectVersion(v.id === detail.versions[0].id ? null : v.id)}>
                      <span className="font-semibold">v{v.version_no}</span> {v.is_valid ? <span className="text-emerald-700">✓ valid</span> : <span className="text-red-600">⚠ {v.conflict_count}</span>}
                      <span className="block text-muted-foreground">{v.note}</span>
                    </button>
                  ))}
                </CardContent>
              </Card>
            </div>
          </div>
        </>
      )}

      {edit && detail && (
        <EditDialog
          saving={!!busy}
          cls={edit}
          detail={detail}
          rooms={rooms}
          faculty={faculty}
          editable={editable}
          onClose={() => setEdit(null)}
          preview={(b) => previewMove(edit, b.day, b.start_slot, b.room_id, b.faculty_id)}
          onSave={async (b, force) => {
            await run("Saving…", async () => {
              await applyMove(edit, b, force);
              setEdit(null);
            });
          }}
          onSuggestion={(s) => applySuggestion(edit, s)}
        />
      )}

      <Dialog open={!!pending} onOpenChange={(o) => !o && setPending(null)}>
        <DialogContent className="max-h-[92dvh] overflow-y-auto sm:max-w-xl">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-red-700">
              <AlertTriangle /> This move creates conflicts
            </DialogTitle>
            <DialogDescription>
              {pending?.cls.course_code} ({pending?.cls.batch_code}) → {detail?.grid.day_names[String(pending?.day)]} {detail?.grid.slots[pending?.start_slot ?? 0]?.start}
            </DialogDescription>
          </DialogHeader>
          {pending && <ConflictList conflicts={pending.result.conflicts} />}
          {pending && <SuggestionList suggestions={pending.result.suggestions} onPick={(s) => applySuggestion(pending.cls, s)} />}
          <DialogFooter>
            <Button variant="outline" onClick={() => setPending(null)}>
              Cancel move
            </Button>
            <Button
              variant="destructive"
              className="h-auto whitespace-normal"
              onClick={async () => {
                const p = pending!;
                setPending(null);
                await run("Saving…", () => applyMove(p.cls, { day: p.day, start_slot: p.start_slot, room_id: p.room_id }, true));
              }}
            >
              Keep anyway (draft, unpublishable)
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

// ---------------------------------------------------------------------------------------------
function ConflictPanel({ conflicts, onHover }: { conflicts: Conflict[]; onHover: (c: Conflict | null) => void }) {
  return (
    <Card className={conflicts.length ? "border-red-300" : "border-emerald-300"}>
      <CardHeader className="pb-2">
        <CardTitle className="flex items-center gap-2 text-sm">
          {conflicts.length ? <AlertTriangle className="size-4 text-red-600" /> : <CheckCircle2 className="size-4 text-emerald-600" />}
          {conflicts.length ? `${conflicts.length} mandatory-constraint violation(s)` : "No conflicts"}
        </CardTitle>
      </CardHeader>
      <CardContent className="max-h-80 space-y-2 overflow-y-auto">
        {conflicts.length === 0 && <p className="text-xs text-muted-foreground">Every hard constraint is satisfied: no double-bookings, correct room types and capacities, exact weekly hours, availability and breaks respected.</p>}
        {conflicts.map((c, i) => (
          <div key={i} className="rounded-md border border-red-200 bg-red-50 p-2 text-xs" onMouseEnter={() => onHover(c)} onMouseLeave={() => onHover(null)}>
            <p className="font-semibold text-red-800">{c.title}</p>
            <p className="text-red-900/90">{c.message}</p>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

function ConflictList({ conflicts }: { conflicts: Conflict[] }) {
  return (
    <div className="max-h-52 space-y-2 overflow-y-auto">
      {conflicts.map((c, i) => (
        <div key={i} className="rounded-md border border-red-200 bg-red-50 p-2 text-sm">
          <p className="font-semibold text-red-800">{c.title}</p>
          <p className="text-red-900/90">{c.message}</p>
        </div>
      ))}
    </div>
  );
}

function SuggestionList({ suggestions, onPick }: { suggestions: Suggestion[]; onPick: (s: Suggestion) => void }) {
  if (!suggestions.length) return <p className="text-sm text-muted-foreground">No conflict-free alternative slot exists for this class right now.</p>;
  return (
    <div>
      <p className="mb-1.5 flex items-center gap-1 text-sm font-medium">
        <Wand2 className="size-4 text-emerald-600" /> Valid alternative slots
      </p>
      <div className="grid grid-cols-2 gap-1.5">
        {suggestions.map((s, i) => (
          <button key={i} onClick={() => onPick(s)} className="rounded-md border border-emerald-300 bg-emerald-50 p-2 text-left text-xs hover:bg-emerald-100">
            <span className="font-semibold">
              {s.day_name} {s.start_time}–{s.end_time}
            </span>
            <span className="block text-muted-foreground">Room {s.room_number}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

function EditDialog({
  saving,
  cls,
  detail,
  rooms,
  faculty,
  editable,
  onClose,
  preview,
  onSave,
  onSuggestion,
}: {
  saving: boolean;
  cls: ClassItem;
  detail: RoutineDetail;
  rooms: Room[];
  faculty: Faculty[];
  editable: boolean;
  onClose: () => void;
  preview: (b: { day: number; start_slot: number; room_id?: number; faculty_id?: number }) => Promise<PreviewResult>;
  onSave: (b: { day: number; start_slot: number; room_id?: number; faculty_id?: number }, force: boolean) => Promise<void>;
  onSuggestion: (s: Suggestion) => void;
}) {
  const [day, setDay] = useState(cls.day);
  const [slot, setSlot] = useState(cls.start_slot);
  const [roomId, setRoomId] = useState(cls.room_id);
  const [facId, setFacId] = useState(cls.faculty_id);
  const [res, setRes] = useState<PreviewResult | null>(null);
  const [checking, setChecking] = useState(false);
  const changed = day !== cls.day || slot !== cls.start_slot || roomId !== cls.room_id || facId !== cls.faculty_id;

  useEffect(() => {
    if (!editable) return;
    let cancelled = false;
    const t = setTimeout(() => {
      setChecking(true);
      preview({ day, start_slot: slot, room_id: roomId !== cls.room_id ? roomId : undefined, faculty_id: facId !== cls.faculty_id ? facId : undefined })
        .then((r) => !cancelled && setRes(r))
        .catch((e) => { if (!cancelled) toast.error(e.message); })
        .finally(() => !cancelled && setChecking(false));
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [day, slot, roomId, facId]);

  const g = detail.grid;
  const body = { day, start_slot: slot, room_id: roomId !== cls.room_id ? roomId : undefined, faculty_id: facId !== cls.faculty_id ? facId : undefined };

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>
            {cls.course_code} · {cls.course_name}
          </DialogTitle>
          <DialogDescription>
            Batch {cls.batch_code} · {cls.course_type} · meeting {cls.session_index + 1} · currently {cls.day_name} {cls.start_time}–{cls.end_time}, room {cls.room_number} ({cls.room_type}), {cls.faculty_name}
          </DialogDescription>
        </DialogHeader>
        {editable ? (
          <>
            <fieldset disabled={saving} className="grid grid-cols-1 gap-5 sm:grid-cols-2">
              <div className="space-y-1">
                <Label>Day</Label>
                <NativeSelect aria-label="Day" value={day} onChange={(e) => { setRes(null); setChecking(true); setDay(Number(e.target.value)); }}>
                  {g.working_days.map((d) => (
                    <option key={d} value={d}>
                      {g.day_names[String(d)]}
                    </option>
                  ))}
                </NativeSelect>
              </div>
              <div className="space-y-1">
                <Label>Start time</Label>
                <NativeSelect aria-label="Start time" value={slot} onChange={(e) => { setRes(null); setChecking(true); setSlot(Number(e.target.value)); }}>
                  {g.slots.slice(0, g.slots.length - cls.num_slots + 1).map((s) => (
                    <option key={s.index} value={s.index}>
                      {s.start} – {g.slots[s.index + cls.num_slots - 1]?.end}
                    </option>
                  ))}
                </NativeSelect>
              </div>
              <div className="space-y-1">
                <Label>Room</Label>
                <NativeSelect aria-label="Room" value={roomId} onChange={(e) => { setRes(null); setChecking(true); setRoomId(Number(e.target.value)); }}>
                  {rooms.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.number} · {r.name} ({r.capacity})
                    </option>
                  ))}
                </NativeSelect>
              </div>
              <div className="space-y-1">
                <Label>Faculty</Label>
                <NativeSelect aria-label="Faculty" value={facId} onChange={(e) => { setRes(null); setChecking(true); setFacId(Number(e.target.value)); }}>
                  {faculty.map((f) => (
                    <option key={f.id} value={f.id}>
                      {f.name}
                    </option>
                  ))}
                </NativeSelect>
              </div>
            </fieldset>
            <div className="min-h-10" aria-live="polite">
              {checking ? (
                <p className="flex items-center text-sm text-muted-foreground">
                  <Loader2 className="mr-1 size-4 animate-spin" /> Checking all constraints…
                </p>
              ) : res && res.conflicts.length === 0 ? (
                <p className="flex items-center gap-1 text-sm text-emerald-700">
                  <CheckCircle2 className="size-4" /> {changed ? "This placement is valid." : "Current placement is valid."}
                </p>
              ) : res ? (
                <ConflictList conflicts={res.conflicts} />
              ) : null}
            </div>
            {!saving && res && res.suggestions.length > 0 && <SuggestionList suggestions={res.suggestions} onPick={onSuggestion} />}
          </>
        ) : (
          <p className="text-sm text-muted-foreground">This class is read-only.</p>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
          {editable && res && res.conflicts.length > 0 && changed && (
            <Button variant="destructive" disabled={saving} onClick={() => onSave(body, true)}>
              Save anyway (draft)
            </Button>
          )}
          {editable && (
            <Button onClick={() => onSave(body, false)} disabled={saving || !changed || checking || !res || res.conflicts.length > 0}>
              Save change
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
