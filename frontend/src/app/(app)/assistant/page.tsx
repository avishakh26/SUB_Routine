"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Bot, Loader2, Send, User as UserIcon } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { ROUTINE_KEY, rememberRoutine } from "@/lib/store";
import type { Diagnostics, RoutineSummary } from "@/lib/types";
import { ComparisonTable } from "@/components/metrics";
import { DiagnosticsCard } from "@/components/diagnostics";
import { NativeSelect } from "@/components/native-select";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";

type ChatResult = {
  reply: string;
  parser: "llm" | "rules";
  routine_id: number | null;
  version_id: number | null;
  options: RoutineSummary[];
  diagnostics: Diagnostics | null;
  constraints: { id: number; description: string }[];
};
type Msg = { role: "user" | "assistant"; content: string; result?: ChatResult };

const EXAMPLES = [
  "Generate routines for batches 881, 882, 883, and 884.",
  "Faculty X is unavailable on Monday.",
  "Move the Database Lab of batch 882 to Wednesday.",
  "Batch 883 should not have classes after 3 PM.",
  "Add another 30-minute break.",
  "Generate three alternative routines.",
  "Explain the conflicts",
  "List rules",
];

/** Minimal markdown: **bold**, bullet lists, line breaks. */
function Markdown({ text }: { text: string }) {
  const lines = text.split("\n");
  return (
    <div className="space-y-1 text-sm leading-relaxed">
      {lines.map((l, i) => {
        const indent = /^\s{2,}-/.test(l);
        const bullet = /^\s*-\s+/.test(l);
        const body = l.replace(/^\s*-\s+/, "");
        const parts = body.split(/(\*\*[^*]+\*\*)/g).map((p, j) => (p.startsWith("**") ? <strong key={j}>{p.slice(2, -2)}</strong> : <span key={j}>{p}</span>));
        if (!l.trim()) return <div key={i} className="h-1" />;
        return bullet ? (
          <div key={i} className={`flex gap-2 ${indent ? "ml-5 text-emerald-800" : "ml-1"}`}>
            <span>•</span>
            <span>{parts}</span>
          </div>
        ) : (
          <p key={i}>{parts}</p>
        );
      })}
    </div>
  );
}

export default function AssistantPage() {
  const router = useRouter();
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [routines, setRoutines] = useState<RoutineSummary[]>([]);
  const [rid, setRid] = useState<number | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api<RoutineSummary[]>("/routines")
      .then((rs) => {
        setRoutines(rs);
        const saved = Number(localStorage.getItem(ROUTINE_KEY));
        setRid(rs.find((r) => r.routine_id === saved)?.routine_id ?? rs[0]?.routine_id ?? null);
      })
      .catch((e) => toast.error(e.message));
    api<{ role: "user" | "assistant"; content: string }[]>("/assistant/history?limit=20")
      .then((h) => setMsgs((current) => current.length ? current : h.map((m) => ({ role: m.role, content: m.content }))))
      .catch(() => {});
  }, []);

  useEffect(() => {
    const list = endRef.current?.parentElement;
    list?.scrollTo({ top: list.scrollHeight, behavior: "smooth" });
  }, [msgs, busy]);

  async function send(text: string) {
    if (!text.trim() || busy) return;
    setMsgs((m) => [...m, { role: "user", content: text }]);
    setInput("");
    setBusy(true);
    try {
      const res = await api<ChatResult>("/assistant/chat", { method: "POST", json: { message: text, routine_id: rid } });
      setMsgs((m) => [...m, { role: "assistant", content: res.reply, result: res }]);
      if (res.routine_id) {
        rememberRoutine(res.routine_id);
        const rs = await api<RoutineSummary[]>("/routines");
        setRoutines(rs);
        setRid(res.routine_id);
      }
    } catch (e) {
      setMsgs((m) => [...m, { role: "assistant", content: `⚠️ ${e instanceof Error ? e.message : "Request failed"}` }]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto flex h-[calc(100dvh-6rem)] md:h-[calc(100dvh-8rem)] xl:h-[calc(100dvh-9rem)] max-w-5xl flex-col gap-5">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">AI Scheduling Assistant</h1>
          <p className="text-sm text-muted-foreground">Plain-English requests are turned into structured rules; the deterministic solver does all scheduling and validation.</p>
        </div>
        <div className="flex w-full min-w-0 items-center gap-2 text-sm sm:w-auto">
          <span className="text-muted-foreground">Working on</span>
          <NativeSelect aria-label="Working routine" disabled={busy} className="flex-1 sm:w-72 sm:flex-none" value={rid ?? ""} onChange={(e) => setRid(e.target.value ? Number(e.target.value) : null)}>
            <option value="">(latest routine)</option>
            {routines.map((r) => (
              <option key={r.routine_id} value={r.routine_id}>
                #{r.routine_id} {r.name}{r.batch_codes?.length ? ` · batches ${r.batch_codes.join(", ")}` : ""}
              </option>
            ))}
          </NativeSelect>
        </div>
      </div>
      <Card className="min-h-52 flex-1">
        <CardContent className="h-full space-y-6 overflow-y-auto px-4 sm:px-6">
          {msgs.length === 0 && (
            <div className="py-6 text-center text-sm text-muted-foreground">
              <Bot className="mx-auto mb-2 size-8" />
              Try one of the examples below.
            </div>
          )}
          {msgs.map((m, i) => (
            <div key={i} className={`flex gap-3 ${m.role === "user" ? "justify-end" : ""}`}>
              {m.role === "assistant" && (
                <div className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary text-primary-foreground">
                  <Bot className="size-4" />
                </div>
              )}
              <div className={`min-w-0 max-w-[85%] [overflow-wrap:anywhere] space-y-3 rounded-xl px-4 py-3 ${m.role === "user" ? "bg-primary text-primary-foreground" : "border bg-background"}`}>
                {m.role === "user" ? <p className="text-sm">{m.content}</p> : <Markdown text={m.content} />}
                {m.result?.diagnostics && <DiagnosticsCard diag={m.result.diagnostics} />}
                {m.result && m.result.options.length > 1 && (
                  <ComparisonTable
                    options={m.result.options}
                    onOpen={(o) => {
                      rememberRoutine(o.routine_id);
                      router.push("/timetable");
                    }}
                  />
                )}
                {m.result?.routine_id && (
                  <div className="flex items-center gap-2">
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        rememberRoutine(m.result!.routine_id!);
                        router.push("/timetable");
                      }}
                    >
                      Open timetable
                    </Button>
                    <span className="text-[10px] text-muted-foreground">parsed by {m.result.parser === "llm" ? "Claude" : "rule engine"}</span>
                  </div>
                )}
              </div>
              {m.role === "user" && (
                <div className="flex size-8 shrink-0 items-center justify-center rounded-full bg-muted">
                  <UserIcon className="size-4" />
                </div>
              )}
            </div>
          ))}
          {busy && (
            <div className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="size-4 animate-spin" /> Parsing request and running the solver…
            </div>
          )}
          <div ref={endRef} />
        </CardContent>
      </Card>
      <div className="flex flex-wrap gap-2">
        {EXAMPLES.map((e) => (
          <button key={e} onClick={() => send(e)} disabled={busy} className="rounded-full border bg-background px-4 py-2 text-sm hover:bg-muted disabled:opacity-50">
            {e}
          </button>
        ))}
      </div>
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          send(input);
        }}
      >
        <Textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              send(input);
            }
          }}
          rows={2}
          placeholder="e.g. Faculty Z is unavailable on Thursday afternoon"
          className="resize-none"
        />
        <Button aria-label="Send message" type="submit" className="h-auto" disabled={busy || !input.trim()}>
          <Send />
        </Button>
      </form>
    </div>
  );
}
