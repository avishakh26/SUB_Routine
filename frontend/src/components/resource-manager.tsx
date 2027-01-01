"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Loader2, Pencil, Plus, Search, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { DAY_SHORT } from "@/lib/types";
import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { NativeSelect } from "@/components/native-select";
import type { Role } from "@/lib/types";

/* eslint-disable @typescript-eslint/no-explicit-any */
type Row = Record<string, any>;

/** "Batches" → "Batch", "Laboratories" → "Laboratory", "Rooms" → "Room". */
function singular(title: string): string {
  if (title === "Faculty" || title === "Faculty Members") return "Faculty member";
  if (/ies$/.test(title)) return title.replace(/ies$/, "y");
  if (/(ch|sh|x|ss)es$/.test(title)) return title.replace(/es$/, "");
  return title.replace(/s$/, "");
}

export type Field = {
  name: string;
  label: string;
  type?: "text" | "number" | "select" | "multiselect" | "days" | "checkbox" | "textarea" | "time" | "json" | "password";
  /** static options or name of a lookup resource ("rooms", "batches", …) */
  options?: { value: string | number; label: string }[];
  lookup?: string;
  lookupLabel?: (r: Row) => string;
  /** keep only lookup rows that fit the current form, e.g. sections of the chosen batch */
  lookupFilter?: (r: Row, form: Row) => boolean;
  /** multiselect: text shown when nothing is picked */
  emptyLabel?: string;
  required?: boolean;
  nullable?: boolean;
  placeholder?: string;
  help?: string;
  hideInTable?: boolean;
  /** shown in the table only (computed column) */
  hideInForm?: boolean;
  render?: (row: Row, lookups: Record<string, Row[]>) => React.ReactNode;
  default?: unknown;
  step?: string;
};

export function ResourceManager({
  title,
  description,
  resource,
  fields,
  writeRole = "committee",
  defaultFilter,
  extra,
  refreshKey,
  onChanged,
}: {
  title: string;
  description?: string;
  resource: string;
  fields: Field[];
  writeRole?: Role;
  defaultFilter?: (r: Row) => boolean;
  extra?: React.ReactNode;
  /** change this to make the table reload (e.g. after a related table changed) */
  refreshKey?: number;
  /** called after a row is saved or deleted */
  onChanged?: () => void;
}) {
  const { can } = useAuth();
  const [error, setError] = useState("");
  const [rows, setRows] = useState<Row[] | null>(null);
  const [lookups, setLookups] = useState<Record<string, Row[]>>({});
  const [editing, setEditing] = useState<Row | null>(null);
  const [form, setForm] = useState<Row>({});
  const [saving, setSaving] = useState(false);
  const [q, setQ] = useState("");

  const lookupNames = useMemo(() => [...new Set(fields.filter((f) => f.lookup).map((f) => f.lookup!))], [fields]);

  const fetchAll = useCallback(async () => {
    const [data, ...lk] = await Promise.all([api<Row[]>(`/${resource}`), ...lookupNames.map((n) => api<Row[]>(`/${n}`))]);
    return { rows: defaultFilter ? data.filter(defaultFilter) : data, lookups: Object.fromEntries(lookupNames.map((n, i) => [n, lk[i]])) };
  }, [resource, lookupNames, defaultFilter]);

  const load = useCallback(
    () =>
      fetchAll().then((d) => {
        setError("");
        setRows(d.rows);
        setLookups(d.lookups);
      }),
    [fetchAll],
  );

  useEffect(() => {
    let alive = true;
    fetchAll()
      .then((d) => {
        if (!alive) return;
        setError("");
        setRows(d.rows);
        setLookups(d.lookups);
      })
      .catch((e) => { if (alive) setError(e.message); });
    return () => {
      alive = false;
    };
  }, [fetchAll]);

  useEffect(() => {
    if (refreshKey) load().catch((e) => toast.error(e.message));
  }, [refreshKey, load]);

  function optionsFor(f: Field, current?: Row) {
    if (f.options) return f.options;
    return (lookups[f.lookup!] ?? [])
      .filter((r) => !current || !f.lookupFilter || f.lookupFilter(r, current))
      .map((r) => ({ value: r.id, label: f.lookupLabel ? f.lookupLabel(r) : r.name ?? r.code ?? String(r.id) }));
  }

  function display(f: Field, row: Row): React.ReactNode {
    if (f.render) return f.render(row, lookups);
    const v = row[f.name];
    if ((v === null || v === undefined || v === "") && f.type === "multiselect") return <span className="text-muted-foreground">{f.emptyLabel ?? "—"}</span>;
    if (v === null || v === undefined || v === "") return <span className="text-muted-foreground">—</span>;
    if (f.type === "checkbox") return v ? "Yes" : "No";
    if (f.type === "days") return (v as number[]).map((d) => DAY_SHORT[d]).join(", ");
    if (f.type === "select") return optionsFor(f).find((o) => String(o.value) === String(v))?.label ?? String(v);
    if (f.type === "multiselect") {
      const labels = (v as unknown[]).map((x) => optionsFor(f).find((o) => String(o.value) === String(x))?.label ?? String(x));
      return labels.length ? labels.join(" + ") : <span className="text-muted-foreground">{f.emptyLabel ?? "—"}</span>;
    }
    if (f.type === "json") return <code className="text-xs">{JSON.stringify(v)}</code>;
    return String(v);
  }

  function openForm(row: Row | null) {
    const init: Row = {};
    for (const f of fields.filter((x) => !x.hideInForm)) {
      const v = row ? row[f.name] : f.default;
      init[f.name] = f.type === "json" ? JSON.stringify(v ?? {}, null, 0) : v ?? (f.type === "checkbox" ? false : f.type === "multiselect" ? [] : f.type === "days" ? (f.nullable ? null : []) : "");
    }
    setForm(init);
    setEditing(row ?? {});
  }

  const formFields = fields.filter((f) => !f.hideInForm);

  async function save() {
    const missing = formFields.filter((f) => {
      if (!f.required || f.type === "checkbox") return false;
      const v = form[f.name];
      return v === null || v === undefined || String(v).trim() === "";
    });
    if (missing.length) {
      toast.error(`Please fill in: ${missing.map((f) => f.label).join(", ")}`);
      return;
    }
    const body: Row = {};
    for (const f of formFields) {
      let v = form[f.name];
      if (f.type === "number") {
        v = v === "" || v === null ? null : Number(v);
        if (v !== null && Number.isNaN(v)) {
          toast.error(`${f.label}: enter a number`);
          return;
        }
      }
      else if (f.type === "select") v = v === "" || v === null ? null : isNaN(Number(v)) ? v : Number(v);
      else if (f.type === "multiselect") {
        const valid = new Set(optionsFor(f, form).map((o) => String(o.value)));
        const picked = ((v as unknown[]) ?? []).filter((x) => valid.has(String(x))).map((x) => (isNaN(Number(x)) ? x : Number(x)));
        v = picked.length ? picked : null;
      }
      else if (f.type === "json") {
        try {
          v = v ? JSON.parse(v) : {};
        } catch {
          toast.error(`${f.label}: invalid JSON`);
          return;
        }
      } else if ((f.type === "text" || f.type === "textarea" || f.type === "time" || f.type === "password" || !f.type) && v === "") v = null;
      if (v === null && !f.nullable && f.default !== undefined) v = f.default;
      body[f.name] = v;
    }
    setSaving(true);
    try {
      if (editing?.id) await api(`/${resource}/${editing.id}`, { method: "PUT", json: { ...editing, ...body } });
      else await api(`/${resource}`, { method: "POST", json: body });
      toast.success(`${singular(title)} saved`);
      setEditing(null);
      await load();
      onChanged?.();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  async function remove(row: Row) {
    if (!confirm(`Delete this ${singular(title).toLowerCase()}? This cannot be undone.`)) return;
    try {
      await api(`/${resource}/${row.id}`, { method: "DELETE" });
      toast.success("Deleted");
      await load();
      onChanged?.();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Delete failed");
    }
  }

  const visible = (rows ?? []).filter((r) => !q || fields.some((f) => {
    if (f.hideInTable) return false;
    const label = display(f, r);
    return [r[f.name], typeof label === "string" ? label : ""].some((v) =>
      v != null && String(typeof v === "object" ? JSON.stringify(v) : v).toLowerCase().includes(q.trim().toLowerCase()),
    );
  }));
  const tableFields = fields.filter((f) => !f.hideInTable);
  const writable = can(writeRole);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
          {description && <p className="text-sm text-muted-foreground">{description}</p>}
        </div>
        <div className="flex w-full items-center gap-3 sm:w-auto sm:max-w-full">
          <div className="relative min-w-0 flex-1">
            <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input aria-label={`Search ${title}`} placeholder="Search…" className="w-full max-w-full pl-10 sm:w-56" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          {writable && (
            <Button onClick={() => openForm(null)}>
              <Plus /> Add
            </Button>
          )}
        </div>
      </div>
      {extra}
      <Card className="py-0">
        <CardContent className="p-0">
          {error ? <p role="alert" className="p-4 text-destructive">{error}</p> : rows === null ? (
            <div className="flex items-center justify-center p-10 text-muted-foreground">
              <Loader2 className="mr-2 animate-spin" /> Loading…
            </div>
          ) : (
            <Table className="max-md:block">
              <TableHeader className="max-md:sr-only">
                <TableRow>
                  {tableFields.map((f) => (
                    <TableHead key={f.name}>{f.label}</TableHead>
                  ))}
                  {writable && <TableHead className="w-24 text-right">Actions</TableHead>}
                </TableRow>
              </TableHeader>
              <TableBody className="max-md:block">
                {visible.length === 0 && (
                  <TableRow>
                    <TableCell colSpan={tableFields.length + Number(writable)} className="py-8 text-center text-muted-foreground">
                      {q.trim() ? "No matching records." : "Nothing here yet."}
                    </TableCell>
                  </TableRow>
                )}
                {visible.map((r) => (
                  <TableRow key={r.id} className="max-md:grid max-md:gap-3 max-md:p-4">
                    {tableFields.map((f) => (
                      <TableCell key={f.name} className="whitespace-normal [overflow-wrap:anywhere] max-md:grid max-md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] max-md:gap-3 max-md:p-0 md:max-w-xs">
                        <span aria-hidden className="font-medium text-muted-foreground md:hidden">{f.label}</span>
                        <div className="min-w-0">{display(f, r)}</div>
                      </TableCell>
                    ))}
                    {writable && (
                      <TableCell className="text-right max-md:flex max-md:justify-end max-md:border-t max-md:p-0 max-md:pt-2 [&>button+button]:ml-2">
                        <Button variant="ghost" size="icon-sm" onClick={() => openForm(r)} aria-label={`Edit ${singular(title)} ${r.id}`} title="Edit">
                          <Pencil />
                        </Button>
                        <Button variant="ghost" size="icon-sm" onClick={() => remove(r)} aria-label={`Delete ${singular(title)} ${r.id}`} title="Delete">
                          <Trash2 className="text-destructive" />
                        </Button>
                      </TableCell>
                    )}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Dialog open={editing !== null} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{editing?.id ? "Edit" : "Add"} {singular(title).toLowerCase()}</DialogTitle>
            <DialogDescription>Fields marked * are required.</DialogDescription>
          </DialogHeader>
          <div className="grid grid-cols-1 gap-5">
            {formFields.map((f) => (
              <FieldInput key={f.name} field={f} value={form[f.name]} options={f.type === "select" || f.type === "multiselect" ? optionsFor(f, form) : undefined} onChange={(v) => setForm((s) => ({ ...s, [f.name]: v }))} />
            ))}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setEditing(null)}>
              Cancel
            </Button>
            <Button onClick={save} disabled={saving}>
              {saving && <Loader2 className="animate-spin" />} Save
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function FieldInput({ field: f, value, onChange, options }: { field: Field; value: any; onChange: (v: any) => void; options?: { value: string | number; label: string }[] }) {
  const id = `f-${f.name}`;
  const label = (
    <Label htmlFor={id}>
      {f.label}
      {f.required && " *"}
    </Label>
  );
  let input: React.ReactNode;
  switch (f.type) {
    case "select":
      input = (
        <NativeSelect id={id} value={value ?? ""} onChange={(e) => onChange(e.target.value)}>
          <option value="">{f.required ? "Select…" : "— none —"}</option>
          {options?.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </NativeSelect>
      );
      break;
    case "multiselect": {
      const sel: string[] = ((value as unknown[]) ?? []).map(String);
      input = options?.length ? (
        <div className="flex flex-wrap gap-2">
          {options.map((o) => {
            const on = sel.includes(String(o.value));
            return (
              <button
                key={o.value}
                type="button"
                aria-pressed={on}
                onClick={() => onChange(on ? sel.filter((x) => x !== String(o.value)) : [...sel, String(o.value)])}
                className={`rounded-md border px-3 py-2 text-sm ${on ? "border-primary bg-primary text-primary-foreground" : "bg-background"}`}
              >
                {o.label}
              </button>
            );
          })}
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">{f.emptyLabel ?? "Nothing to choose from."}</p>
      );
      break;
    }
    case "checkbox":
      input = (
        <label className="flex items-center gap-2 text-sm">
          <input id={id} type="checkbox" className="size-4" checked={!!value} onChange={(e) => onChange(e.target.checked)} /> {f.help ?? "Enabled"}
        </label>
      );
      break;
    case "days": {
      const sel: number[] = value ?? [];
      input = (
        <div className="flex flex-wrap gap-2">
          {[6, 0, 1, 2, 3, 4, 5].map((d) => {
            const on = sel.includes(d);
            return (
              <button
                key={d}
                type="button"
                aria-pressed={on}
                onClick={() => onChange(on ? sel.filter((x) => x !== d) : [...sel, d])}
                className={`rounded-md border px-3 py-2 text-sm ${on ? "border-primary bg-primary text-primary-foreground" : "bg-background"}`}
              >
                {DAY_SHORT[d]}
              </button>
            );
          })}
          {f.nullable && (
            <button type="button" className="px-2 text-xs text-muted-foreground underline" onClick={() => onChange(null)}>
              all days
            </button>
          )}
        </div>
      );
      break;
    }
    case "textarea":
    case "json":
      input = <Textarea id={id} value={value ?? ""} onChange={(e) => onChange(e.target.value)} placeholder={f.placeholder} rows={f.type === "json" ? 2 : 3} className={f.type === "json" ? "font-mono text-xs" : ""} />;
      break;
    case "time":
      input = <Input id={id} type="time" value={value ?? ""} onChange={(e) => onChange(e.target.value)} />;
      break;
    case "password":
      input = <Input id={id} type="password" autoComplete="new-password" value={value ?? ""} onChange={(e) => onChange(e.target.value)} />;
      break;
    case "number":
      input = <Input id={id} type="number" step={f.step ?? "any"} value={value ?? ""} onChange={(e) => onChange(e.target.value)} placeholder={f.placeholder} />;
      break;
    default:
      input = <Input id={id} value={value ?? ""} onChange={(e) => onChange(e.target.value)} placeholder={f.placeholder} />;
  }
  return (
    <div className="space-y-2">
      {f.type !== "checkbox" || f.help ? label : null}
      {input}
      {f.help && f.type !== "checkbox" && <p className="text-xs text-muted-foreground">{f.help}</p>}
    </div>
  );
}

export function PageCard({ title, description, children }: { title: string; description?: string; children: React.ReactNode }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        {description && <CardDescription>{description}</CardDescription>}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}
