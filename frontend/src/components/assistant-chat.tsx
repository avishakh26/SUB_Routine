"use client";

import { useEffect, useRef, useState } from "react";
import { useAssistantVoice } from "./use-assistant-voice";
import { useRouter } from "next/navigation";
import { Bot, History, Loader2, Mic, Square, SquarePen, Volume2, Send, User as UserIcon } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { ROUTINE_KEY, rememberRoutine } from "@/lib/store";
import type { Diagnostics, RoutineSummary } from "@/lib/types";
import { ComparisonTable } from "@/components/metrics";
import { DiagnosticsCard } from "@/components/diagnostics";
import { RoutinePicker } from "@/components/routine-picker";
import { RobotBuddy } from "@/components/robot-buddy";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";

type ChatResult = {
  reply: string;
  parser: "llm" | "local" | "rules";
  pending?: unknown[];
  routine_id: number | null;
  version_id: number | null;
  options: RoutineSummary[];
  diagnostics: Diagnostics | null;
  constraints: { id: number; description: string }[];
};
type Msg = { role: "user" | "assistant"; content: string; result?: ChatResult };
type Chat = { id: string; title: string; updated_at: string };
type Saved = { role: Msg["role"]; content: string; payload: Partial<ChatResult> };

const CHAT_KEY = "rt_chat";
const newChatId = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 10);

/** Saved replies keep their routine link; comparison tables and diagnostics are not stored. */
function restore({ role, content, payload }: Saved): Msg {
  if (role === "user" || !payload.parser) return { role, content };
  return { role, content, result: { reply: content, parser: payload.parser, routine_id: payload.routine_id ?? null, version_id: payload.version_id ?? null, pending: payload.pending, options: [], diagnostics: null, constraints: [] } };
}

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

export function AssistantChat({ onOpenRoutine }: { onOpenRoutine?: () => void }) {
  const [batch, setBatch] = useState("");
  const [loadFailed, setLoadFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const examples = ["List rooms", "List courses", "List batches", "List rules", "Explain the conflicts", "Help"];
  if (batch) examples.push(`Generate one routine for batch ${batch}`);
  const router = useRouter();
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const voice = useAssistantVoice(input, setInput);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [routines, setRoutines] = useState<RoutineSummary[]>([]);
  const [rid, setRid] = useState<number | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const [chats, setChats] = useState<Chat[]>([]);
  const [chatId, setChatId] = useState<string | null>(null);
  const [loadedId, setLoadedId] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const loadingChat = !chatId || loadedId !== chatId;

  const fetchChats = (signal?: AbortSignal) => api<Chat[]>("/assistant/conversations", { signal });

  function openChat(id: string) {
    voice.clearNotice();
    localStorage.setItem(CHAT_KEY, id);
    setMsgs([]);
    setLoadedId(null);
    setChatId(id);
    setReload((n) => n + 1);
  }

  useEffect(() => {
    if (!chatId) return;
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(12000)]);
    api<Saved[]>(`/assistant/history?limit=100&conversation_id=${encodeURIComponent(chatId)}`, { signal })
      .then((history) => { if (!controller.signal.aborted) setMsgs(history.map(restore)); })
      .catch(() => { if (!controller.signal.aborted) setMsgs([{ role: "assistant", content: "Could not load this chat. Choose it again from History to retry." }]); })
      .finally(() => { if (!controller.signal.aborted) setLoadedId(chatId); });
    return () => controller.abort();
  }, [chatId, reload]);

  useEffect(() => {
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(12000)]);
    // reopen the chat used last, else the newest saved one
    fetchChats(signal)
      .catch((): Chat[] => [])
      .then((list) => {
        if (controller.signal.aborted) return;
        setChats(list);
        setChatId((current) => current ?? localStorage.getItem(CHAT_KEY) ?? list[0]?.id ?? newChatId());
      });
    api<{ code: string }[]>("/batches", { signal })
      .then((batches) => setBatch(batches[0]?.code ?? ""))
      .catch(() => {});
    api<RoutineSummary[]>("/routines", { signal }).then((rs) => {
      if (controller.signal.aborted) return;
      setRoutines(rs);
      const saved = Number(localStorage.getItem(ROUTINE_KEY));
      setRid(rs.find((r) => r.routine_id === saved)?.routine_id ?? rs[0]?.routine_id ?? null);
      setLoadFailed(false);
      setReady(true);
    }).catch(() => {
      if (!controller.signal.aborted) setLoadFailed(true);
    });
    return () => controller.abort();
  }, [attempt]);

  useEffect(() => {
    const list = endRef.current?.parentElement;
    list?.scrollTo({ top: list.scrollHeight, behavior: "smooth" });
  }, [msgs, busy]);

  async function send(text: string) {
    if (!text.trim() || busy || !ready || loadingChat || voice.listening) return;
    localStorage.setItem(CHAT_KEY, chatId!);
    voice.clearNotice();
    setMsgs((m) => [...m, { role: "user", content: text }]);
    setInput("");
    setBusy(true);
    try {
      const res = await api<ChatResult>("/assistant/chat", { method: "POST", signal: AbortSignal.timeout(180000), json: { message: text, routine_id: rid, conversation_id: chatId } });
      setMsgs((m) => [...m, { role: "assistant", content: res.reply, result: res }]);
      if (res.routine_id && res.version_id) {
        rememberRoutine(res.routine_id);
        if (res.options.length) {
          setRoutines((old) => [...res.options, ...old.filter((r) => !res.options.some((o) => o.routine_id === r.routine_id))]);
        }
        setRid(res.routine_id);
      }
    } catch (e) {
      setInput((draft) => draft || text);
      const message = (e instanceof ApiError && e.status === 0) || e instanceof DOMException
        ? "Connection interrupted. Check the timetable before sending again. The request may have completed."
        : e instanceof Error ? e.message : "Request failed";
      setMsgs((m) => [...m, { role: "assistant", content: message }]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={onOpenRoutine ? "flex min-h-0 flex-1 flex-col gap-3" : "mx-auto flex h-[calc(100dvh-6rem)] min-h-[32rem] max-w-5xl flex-col gap-4 sm:h-[calc(100dvh-7rem)] md:h-[calc(100dvh-8rem)] xl:h-[calc(100dvh-9rem)]"}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        {!onOpenRoutine && <h1 className="text-2xl font-semibold tracking-tight">AI Scheduling Assistant</h1>}
        <RoutinePicker routines={routines} selected={rid} disabled={busy || !ready} onChange={setRid} />
      </div>
      <div className="flex shrink-0 justify-end gap-2">
        <DropdownMenu onOpenChange={(open) => { if (open) fetchChats().then(setChats).catch(() => {}); }}>
          <DropdownMenuTrigger disabled={busy} render={<Button variant="outline" size="sm" />}>
            <History /> History
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="max-h-80 w-80 max-w-[calc(100vw-2rem)]">
            {chats.length === 0 && <p className="px-2 py-1.5 text-sm text-muted-foreground">No saved chats yet.</p>}
            {chats.map((c) => (
              <DropdownMenuItem key={c.id} onClick={() => openChat(c.id)} aria-current={c.id === chatId || undefined}
                className={`flex-col items-start gap-0.5 ${c.id === chatId ? "bg-primary/20" : ""}`}>
                <span className="w-full truncate">{c.title}</span>
                <span className="text-xs text-muted-foreground">{new Date(c.updated_at).toLocaleString()}</span>
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
        <Button variant="outline" size="sm" disabled={busy} onClick={() => openChat(newChatId())}>
          <SquarePen /> New chat
        </Button>
      </div>
      {loadFailed && (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-2 text-sm">
          Could not load the assistant. Your draft is still here.
          <Button variant="outline" size="sm" onClick={() => { setLoadFailed(false); setAttempt((n) => n + 1); }}>Reconnect</Button>
        </div>
      )}
      <Card className="min-h-28 flex-1 py-3">
        <CardContent role="log" aria-label="Conversation" className="min-h-0 flex-1 space-y-4 overflow-y-auto px-3 sm:px-4">
          {msgs.length === 0 && (
            <div className="py-6 text-center text-sm text-muted-foreground">
              <RobotBuddy className="mx-auto mb-3 h-32 w-32" />
              {ready ? "List rooms, edit courses or generate a schedule. Try “Set room #1 capacity to 60” with an ID from your room list." : loadFailed ? "Waiting for a connection." : "Connecting…"}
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
                {m.result?.pending && i === msgs.length - 1 && (
                  <div className="flex gap-2">
                    <Button size="sm" disabled={busy} onClick={() => send("yes")}>Apply</Button>
                    <Button size="sm" variant="outline" disabled={busy} onClick={() => send("no")}>Cancel</Button>
                  </div>
                )}
                {m.result && m.result.options.length > 1 && (
                  <ComparisonTable
                    options={m.result.options}
                    onOpen={(o) => {
                      rememberRoutine(o.routine_id);
                      onOpenRoutine?.();
                      router.push("/timetable");
                    }}
                  />
                )}
                {!!m.result?.routine_id && !!m.result.version_id && (
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        rememberRoutine(m.result!.routine_id!);
                        onOpenRoutine?.();
                        router.push("/timetable");
                      }}
                    >
                      Open timetable
                    </Button>

                  </div>
                )}
                {m.role === "assistant" && (
                  <div className="flex flex-wrap items-center gap-2">
                    <Button type="button" variant="secondary" size="xs" disabled={voice.listening}
                      onClick={() => voice.read(i, m.content)}>
                      {voice.reading === i ? <><Square /> Stop reading</> : <><Volume2 /> Read aloud</>}
                    </Button>
                    {m.result && <span className="text-xs text-muted-foreground">{m.result.parser === "llm" ? "Claude" : m.result.parser === "local" ? "Local AI" : "Built-in scheduling assistant"}</span>}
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
      <div className="flex shrink-0 gap-2 overflow-x-auto pb-1">
        {examples.map((e) => (
          <button key={e} onClick={() => { voice.clearNotice(); setInput(e); }} disabled={busy || voice.listening} className="shrink-0 rounded-full border bg-background px-4 py-2 text-sm hover:bg-muted disabled:opacity-50">
            {e}
          </button>
        ))}
      </div>
      <p role="status" id="voice-status" className="text-xs text-muted-foreground">
        {voice.listening ? "Listening in English… Tap stop to finish." : voice.notice || "Dictate in English. Your browser may send audio to its speech service."}
      </p>
      <form
        className="flex items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          send(input);
        }}
      >
        <Button type="button" size="icon" variant={voice.listening ? "destructive" : "outline"}
          aria-label={voice.listening ? "Stop listening" : "Dictate message"}
          aria-describedby="voice-status" aria-pressed={voice.listening}
          onClick={voice.dictate}>
          {voice.listening ? <Square /> : <Mic />}
        </Button>
        <Textarea
          readOnly={voice.listening}
          value={input}
          onChange={(e) => { voice.clearNotice(); setInput(e.target.value); }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              send(input);
            }
          }}
          aria-label="Message the assistant"
          maxLength={2000}
          rows={2}
          placeholder="Ask a question or describe a change…"
          className="max-h-32 resize-none"
        />
        <Button aria-label="Send message" type="submit" size="icon" disabled={voice.listening || !ready || loadingChat || busy || !input.trim()}>
          <Send />
        </Button>
      </form>
    </div>
  );
}
