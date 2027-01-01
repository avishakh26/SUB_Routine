"""Conversational scheduling assistant.

The LLM (Claude) is used strictly to *parse* natural language into structured actions and to
phrase explanations of deterministic diagnostics. Every schedule is produced and validated by
the CP-SAT engine. When no LLM credential is configured (or the call fails) a deterministic
rule-based parser handles the same commands.
"""
from __future__ import annotations

import json
import logging
import os
import re
from difflib import SequenceMatcher
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..config import get_settings
from ..schemas import constraint_error
from ..scheduler.builder import current_session
from ..scheduler.problem import DAY_NAMES, to_hhmm, to_min
from ..scheduler.solver import STRATEGIES
from . import local_model, records, routines as rs

log = logging.getLogger(__name__)


class ParsedAction(BaseModel):
    """Use the same strict schema for the provider request and its response."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    type: Literal[
        "generate", "add_constraint", "remove_constraint", "move_class", "add_break",
        "regenerate", "list_constraints", "explain", "help",
    ]
    constraint_kind: Literal[
        "faculty_unavailable", "batch_no_class_after", "batch_no_class_before",
        "batch_day_off", "pin_course_day", "avoid_course_day", "room_unavailable",
        "max_daily_hours_batch",
    ] | None
    batches: list[str]
    faculty: str | None
    course: str | None
    room: str | None
    day: str | None
    start: str | None
    end: str | None
    time: str | None
    duration_minutes: int | None
    count: int | None
    hours: float | None
    constraint_id: int | None


class ParsedInstruction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    actions: list[ParsedAction | records.RecordAction]


ACTION_SCHEMA = ParsedInstruction.model_json_schema()

SYSTEM_PROMPT = """You translate a university routine-committee member's instruction into structured scheduling actions.
You never produce timetables yourself; a deterministic solver does that.

Action types:
- generate: create new routines. Put batch codes in `batches` (empty = all batches). `count` = number of alternative routines requested (null if not stated).
- add_constraint: a lasting rule. Set constraint_kind:
  faculty_unavailable (faculty, day, optional start/end), batch_no_class_after (batches, time),
  batch_no_class_before (batches, time), batch_day_off (batches, day), pin_course_day (course, batches, day, optional start),
  avoid_course_day (course, batches, day), room_unavailable (room, day, optional start/end), max_daily_hours_batch (batches, hours).
- move_class: move a specific course of a batch to a day and optional start time.
- add_break: duration_minutes, optional start time and day. Include any named batch codes in batches. Empty batches means university-wide.
- regenerate: re-run the solver on the current routine.
- remove_constraint: delete rule `constraint_id`.
- list_constraints, explain (explain conflicts of the current routine), help.

Times are 24h "HH:MM" (3 PM -> "15:00"). Days are full English names. Copy faculty/course/room names as written.
A message may contain several actions; return them in order.""" + records.PROMPT


# ============================================================================ helpers
DAY_RE = r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)\b"
NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "a couple of": 2, "several": 3}


def parse_day(text: str | None) -> int | None:
    if not text:
        return None
    t = text.strip().lower()[:3]
    for i, n in enumerate(DAY_NAMES):
        if n.lower().startswith(t):
            return i
    return None


def parse_time(text: str | None) -> str | None:
    if not text:
        return None
    t = text.strip().lower().replace(".", "")
    mt = re.match(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$", t)
    if not mt:
        return None
    h, mi, ap = int(mt.group(1)), int(mt.group(2) or 0), mt.group(3)
    if ap and not 1 <= h <= 12:
        return None
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    if ap is None and not t.startswith("0") and 1 <= h <= 6:  # "after 3" in a working-day context → 15:00
        h += 12
    if h > 23 or mi > 59:
        return None
    return f"{h:02d}:{mi:02d}"


TIME_RE = r"(\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?)"


def _sim(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


class Catalog:
    def __init__(self, db: Session):
        self.db = db
        self.batches = list(db.scalars(select(m.Batch).order_by(m.Batch.code)))
        self.faculty = list(db.scalars(select(m.Faculty).order_by(m.Faculty.name)))
        self.rooms = list(db.scalars(select(m.Room).order_by(m.Room.number)))
        self.assignments = list(db.scalars(select(m.CourseAssignment)))

    def batch(self, code: str) -> m.Batch | None:
        code = str(code).strip().lower().replace("batch", "").strip()
        return next((b for b in self.batches if b.code.lower() == code), None)

    def find_faculty(self, name: str | None) -> m.Faculty | None:
        if not name:
            return None
        n = name.strip().lower()
        for f in self.faculty:
            if f.code.lower() == n or f.name.lower() == n:
                return f
        best = max(self.faculty, key=lambda f: max(_sim(n, f.name), _sim(n, f.code)), default=None)
        if best and max(_sim(n, best.name), _sim(n, best.code)) >= 0.75:
            return best
        return None

    def faculty_in_text(self, text: str) -> m.Faculty | None:
        t = text.lower()
        hits = []
        for f in self.faculty:
            for cand in (f.name, f.code):
                if re.search(r"(?<![\w])" + re.escape(cand.lower()) + r"(?![\w])", t):
                    hits.append((len(cand), f))
        return max(hits, key=lambda h: h[0])[1] if hits else None

    def room(self, ref: str | None) -> m.Room | None:
        if not ref:
            return None
        r = str(ref).lower().replace("room", "").strip()
        return next((x for x in self.rooms if x.number.lower() == r or x.name.lower() == r), None)

    def assignment(self, course: str | None, batch: m.Batch | None) -> m.CourseAssignment | None:
        if not course:
            return None
        c = course.strip().lower()
        pool = [a for a in self.assignments if batch is None or a.batch_id == batch.id]
        for a in pool:
            if a.course.code.lower() == c or a.course.code.lower().replace(" ", "") == c.replace(" ", ""):
                return a
        scored = sorted(pool, key=lambda a: -max(_sim(c, a.course.name), 1.0 if c in a.course.name.lower() else 0))
        if scored:
            a = scored[0]
            if c in a.course.name.lower() or _sim(c, a.course.name) >= 0.7:
                return a
        return None

    def course_in_text(self, text: str, batch: m.Batch | None) -> m.CourseAssignment | None:
        t = text.lower()
        pool = [a for a in self.assignments if batch is None or a.batch_id == batch.id]
        hits = []
        for a in pool:
            for cand in (a.course.code, a.course.name):
                if cand.lower() in t or cand.lower().replace(" ", "") in t.replace(" ", ""):
                    hits.append((len(cand), a))
        return max(hits, key=lambda h: h[0])[1] if hits else None


# ============================================================================ rule-based parser
def rule_parse(text: str, cat: Catalog) -> list[dict]:
    actions: list[dict] = []
    joined = r"\s+(?:and then|then|and)\s+(?=(?:generate|regenerate|list|show|remove|delete|add|move|explain)\b)"
    for sentence in [s for s in re.split(r"(?<=[.!?;])\s+|\n+|" + joined, text, flags=re.I) if s.strip()]:
        actions += _rule_parse_one(sentence.strip(), cat)
    return actions or [_blank("help")]


def _blank(t: str, **kw) -> dict:
    d = {k: None for k in ("constraint_kind", "faculty", "course", "room", "day", "start", "end", "time", "duration_minutes", "count", "hours", "constraint_id")}
    d.update(type=t, batches=[])
    d.update(kw)
    return d


def _time_window(text: str) -> tuple[str | None, str | None]:
    """Preserve invalid times so dispatch rejects them instead of widening a closure."""
    def value(raw: str) -> str:
        return parse_time(raw) or raw.strip()

    span = re.search(r"(?:from|between)\s+" + TIME_RE + r"\s*(?:-|to|and|–)\s*" + TIME_RE, text)
    if span:
        return value(span.group(1)), value(span.group(2))
    after = re.search(r"\b(?:after|from)\s+" + TIME_RE, text)
    before = re.search(r"\b(?:before|until)\s+" + TIME_RE, text)
    start = value(after.group(1)) if after else ("12:00" if "afternoon" in text else None)
    end = value(before.group(1)) if before else ("12:00" if "morning" in text else None)
    return start, end


def _rule_parse_one(s: str, cat: Catalog) -> list[dict]:
    t = s.lower()
    batch_codes = [b.code for b in cat.batches if re.search(r"(?<!\d)" + re.escape(b.code.lower()) + r"(?!\d)", t)]
    # keep batch numbers that don't exist, so the action is refused instead of applied to everyone
    named = re.search(r"\bbatch(?:es)?\s+((?:\d+(?!\s*(?:-|min|h))(?:\s*(?:,\s*and|,|and|&)\s*)?)+)", t)
    if named:
        batch_codes += [n for n in re.findall(r"\d+", named.group(1)) if n not in batch_codes]
    day_m = re.search(DAY_RE, t)
    day = DAY_NAMES[parse_day(day_m.group(1))] if day_m else None
    count = None
    cm = re.search(r"\b(\d+|one|two|three|four|several|a couple of)\s+(?:alternative|different|distinct|options?|versions?|routines?|schedules?)", t)
    if cm:
        count = int(cm.group(1)) if cm.group(1).isdigit() else NUM_WORDS.get(cm.group(1))

    if re.search(r"\b(list|show)\b.*\b(constraints?|rules?)\b", t):
        return [_blank("list_constraints")]
    rm = re.search(r"\b(remove|delete|drop)\b.*\b(constraint|rule)\s*#?\s*(\d+)", t)
    if rm:
        return [_blank("remove_constraint", constraint_id=int(rm.group(3)))]
    if re.search(r"\b(explain|why)\b", t) and not re.search(r"\bgenerate\b", t):
        return [_blank("explain")]
    if re.search(r"\b(re-?generate|re-?run|re-?solve|re-?optimi[sz]e)\b", t):
        return [_blank("regenerate")]

    # break
    if re.search(r"\bbreak\b", t) and re.search(r"\b(add|another|new|insert|extra|include)\b", t):
        dur = re.search(r"(\d+)\s*-?\s*(?:min|minute)", t)
        hr = re.search(r"(\d+(?:\.\d+)?)\s*-?\s*(?:h|hour)", t)
        minutes = int(dur.group(1)) if dur else int(float(hr.group(1)) * 60) if hr else 30
        at = re.search(r"\b(?:at|from)\s+" + TIME_RE, t)
        start = (parse_time(at.group(1)) or at.group(1).strip()) if at else None
        return [_blank("add_break", duration_minutes=minutes, start=start, day=day, batches=batch_codes)]

    # generate
    if re.search(r"\b(generate|create|make|build|produce|prepare)\b", t) and re.search(r"\b(routines?|schedules?|timetables?|alternatives?|options?)\b", t):
        return [_blank("generate", batches=batch_codes, count=count)]

    fac = cat.faculty_in_text(s)
    # faculty unavailability
    if fac and re.search(r"\b(unavailable|not available|absent|on leave|can ?not teach|can't teach|cannot|busy|away)\b", t):
        start, end = _time_window(t)
        return [_blank("add_constraint", constraint_kind="faculty_unavailable", faculty=fac.name, day=day, start=start, end=end)]

    # batch time restrictions
    if batch_codes:
        aft = re.search(r"\b(?:after|later than|beyond)\s+" + TIME_RE, t)
        bef = re.search(r"\b(?:before|earlier than)\s+" + TIME_RE, t)
        neg = re.search(r"\b(no|not|shouldn't|should not|must not|mustn't|never|avoid|free)\b", t)
        if neg and aft and re.search(r"\bclass", t):
            return [_blank("add_constraint", constraint_kind="batch_no_class_after", batches=batch_codes, time=parse_time(aft.group(1)))]
        if neg and bef and re.search(r"\bclass", t):
            return [_blank("add_constraint", constraint_kind="batch_no_class_before", batches=batch_codes, time=parse_time(bef.group(1)))]
        if day and re.search(r"\b(day off|off on|free on|no classes? on|holiday)\b", t):
            return [_blank("add_constraint", constraint_kind="batch_day_off", batches=batch_codes, day=day)]
        if not neg and re.search(r"\bonly\b", t) and re.search(r"\bclass", t) and bool(aft) != bool(bef):
            kind = "batch_no_class_after" if bef else "batch_no_class_before"
            return [_blank("add_constraint", constraint_kind=kind, batches=batch_codes, time=parse_time((bef or aft).group(1)))]
        hrs = re.search(r"(?:max(?:imum)?|at most|no more than)\s+(\d+(?:\.\d+)?)\s*(?:h|hours)", t)
        if hrs:
            return [_blank("add_constraint", constraint_kind="max_daily_hours_batch", batches=batch_codes, hours=float(hrs.group(1)))]

    # move / pin a course
    if re.search(r"\b(move|shift|reschedule|put|place|schedule)\b", t) and day:
        b = cat.batch(batch_codes[0]) if batch_codes else None
        ca = cat.course_in_text(s, b)
        at = re.search(r"\b(?:at|from)\s+" + TIME_RE, t)
        return [_blank("move_class", batches=batch_codes, course=ca.course.code if ca else None, day=day, start=(parse_time(at.group(1)) or at.group(1).strip()) if at else None)]
    if re.search(r"\b(room|lab)\b", t) and re.search(r"\b(unavailable|maintenance|closed|out of service)\b", t):
        rm2 = re.search(r"\broom\s+(\w+)", t)
        start, end = _time_window(t)
        return [_blank("add_constraint", constraint_kind="room_unavailable",
                       room=rm2.group(1) if rm2 else None, day=day, start=start, end=end)]
    if re.search(r"\b(help|what can you)\b", t):
        return [_blank("help")]
    return [_blank("help")]


# ============================================================================ LLM parser
def _llm_available() -> bool:
    s = get_settings()
    flag = os.getenv("LLM_ENABLED", "auto").lower()
    if flag == "false" or not s.llm_enabled:
        return False
    if flag == "true":
        return True
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))


def _catalog_context(cat: Catalog, sess: m.AcademicSession) -> str:
    return json.dumps(
        {
            "working_days": [DAY_NAMES[d] for d in sess.working_days],
            "hours": f"{sess.day_start}-{sess.day_end}",
            "batches": [b.code for b in cat.batches],
            "faculty": [f"{f.name} ({f.code})" for f in cat.faculty],
            "courses": sorted({f"{a.course.code} {a.course.name} [batch {a.batch.code}]" for a in cat.assignments}),
            "rooms": [f"{r.number} {r.name}" for r in cat.rooms],
        }
    )


def llm_parse(text: str, cat: Catalog, sess: m.AcademicSession) -> list[dict] | None:
    if not _llm_available():
        return None
    try:
        import anthropic

        client = anthropic.Anthropic(timeout=10.0, max_retries=0)
        resp = client.beta.messages.create(
            model=get_settings().anthropic_model,
            max_tokens=4000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=SYSTEM_PROMPT,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": ACTION_SCHEMA}},
            messages=[{"role": "user", "content": f"University data: {_catalog_context(cat, sess)}\n\nInstruction: {text}"}],
        )
    except Exception as exc:  # Provider unavailable: retain offline support.
        log.warning("LLM request failed, using rule parser: %s", type(exc).__name__)
        return None
    # A received refusal or incomplete plan must not be reinterpreted as a
    # different set of commands by the offline parser.
    if resp.stop_reason != "end_turn":
        raise rs.RoutineError("Claude did not complete the request. No changes were made.", 422)
    raw = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        plan = ParsedInstruction.model_validate_json(raw)
    except ValidationError:
        raise rs.RoutineError("Claude returned an invalid action plan. No changes were made.", 422) from None
    if not plan.actions:
        raise rs.RoutineError("Claude returned an empty action plan. No changes were made.", 422)
    return [action.model_dump() for action in plan.actions]


def local_parse(text: str, cat: Catalog, sess: m.AcademicSession) -> list[dict] | None:
    raw = local_model.ask(SYSTEM_PROMPT, f"University data: {_catalog_context(cat, sess)}\n\nInstruction: {text}", ACTION_SCHEMA)
    if raw is None:
        return None
    try:
        plan = ParsedInstruction.model_validate_json(raw)
    except ValidationError:
        plan = None
    if not plan or not plan.actions:
        raise rs.RoutineError("I did not understand that. No changes were made. Try rewording it.", 422)
    return [action.model_dump() for action in plan.actions]


def llm_explain(summary: str, facts: dict) -> str | None:
    """Optional: rephrase deterministic diagnostics in plain language (facts are authoritative)."""
    if not _llm_available():
        return None
    try:
        import anthropic

        client = anthropic.Anthropic(timeout=10.0, max_retries=0)
        resp = client.beta.messages.create(
            model=get_settings().anthropic_model,
            max_tokens=1500,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low"},
            system="You explain timetable-solver diagnostics to a non-technical university committee in at most 5 short bullet points, "
            "then list the concrete fixes given. Use only the facts provided; never invent rooms, people or times.",
            messages=[{"role": "user", "content": f"{summary}\n\nFacts (JSON): {json.dumps(facts)[:6000]}"}],
        )
        if resp.stop_reason != "end_turn":
            return None
        return next((b.text for b in resp.content if b.type == "text"), None)
    except Exception as exc:  # noqa: BLE001
        log.warning("LLM explain failed: %s", type(exc).__name__)
        return None


# ============================================================================ executor
class Assistant:
    def __init__(self, db: Session, user: m.User | None, routine_id: int | None = None, time_limit: float | None = None, conversation_id: str | None = None):
        self.conversation_id = conversation_id
        self.db = db
        self.user = user
        self.uid = user.id if user else None
        self.cat = Catalog(db)
        self.sess = current_session(db)
        self.routine = db.get(m.GeneratedRoutine, routine_id) if routine_id is not None else None
        if routine_id is not None and self.routine is None:
            raise rs.RoutineError("Routine not found", 404)
        if self.routine is not None:
            self.sess = db.get(m.AcademicSession, self.routine.academic_session_id)
        self.time_limit = time_limit
        self.result: dict = {"actions": [], "routine_id": routine_id, "version_id": None, "options": [], "diagnostics": None, "constraints": []}

    # ---------------------------------------------------------------- entry
    def handle(self, text: str) -> dict:
        word = text.lower().strip().rstrip(".!")
        pending = self._pending() if word in {"yes", "apply", "no", "cancel"} else None
        if pending and word in {"no", "cancel"}:
            return self._finish(text, "Cancelled. Nothing was changed.")
        # Answer common read-only questions locally even during a provider outage.
        query = text.lower().strip().rstrip("?.!")
        if query in {"list batches", "show batches", "how many students", "how many batches"}:
            actions = [{"type": "batch_summary"}]
        elif query in {"help", "what can you do", "hello", "hi"}:
            actions = [_blank("help")]
        else:
            actions = None
        if record := records.local_record(text):
            actions = [record]
        parser = "rules"
        if pending:
            actions, parser = pending, "local"
        elif actions is None and get_settings().local_llm_model:
            if (actions := local_parse(text, self.cat, self.sess)) is not None:
                parser = "local"
        elif actions is None:
            if (actions := llm_parse(text, self.cat, self.sess)) is not None:
                parser = "llm"
        if actions is None:
            actions = rule_parse(text, self.cat)
            parser = "rules"
        self.result["parser"] = parser
        self.result["parsed"] = actions
        # a small local model can misread a request, so its changes wait for the user's yes
        if parser == "local" and not pending and any(a["type"] not in local_model.READ_ONLY for a in actions):
            if any(a["type"] == "delete_record" for a in actions):
                raise rs.RoutineError("To delete one record, send Delete <resource> #ID.", 422)
            self.result["pending"] = actions
            lines = "\n".join(f"- {local_model.describe(a)}" for a in actions)
            return self._finish(text, f"Please check this before I do it:\n{lines}\n\nReply **yes** to apply or **no** to cancel.")
        replies: list[str] = []
        needs_regen = False
        affected_fac: set[int] = set()
        affected_batch: set[int] = set()
        record_actions = [a for a in actions if "resource" in a]
        if record_actions:
            if len(record_actions) != len(actions):
                raise rs.RoutineError("Send catalog edits separately from scheduling commands.", 422)
            for a in actions:
                if a["type"] == "delete_record" and (len(actions) != 1 or records.local_record(text) != a):
                    raise rs.RoutineError("To delete one record, send Delete <resource> #ID.", 422)
                replies.append(records.execute(self.db, self.user, a))
                self.result["actions"].append({"type": a["type"], "resource": a["resource"]})
            if any(a["type"] != "list_records" for a in actions):
                replies.append("Regenerate the routine to apply catalog changes to the schedule.")
            actions = []
        for a in actions:
            try:
                reply, regen, fac_ids, batch_ids = self._dispatch(a)
            except rs.RoutineError as e:
                reply, regen, fac_ids, batch_ids = f"⚠️ {e}", False, set(), set()
            replies.append(reply)
            needs_regen |= regen
            affected_fac |= fac_ids
            affected_batch |= batch_ids
        if needs_regen:
            replies.append(self._regenerate(affected_fac, affected_batch))
        self.db.commit()
        return self._finish(text, "\n\n".join(r for r in replies if r))

    def _finish(self, text: str, reply: str) -> dict:
        self._log(text, reply)
        self.result["reply"] = reply
        return self.result

    def _pending(self) -> list[dict] | None:
        """Changes proposed by the previous reply in this chat; any later reply replaces them."""
        rows = self.db.scalars(select(m.ChatMessage).where(m.ChatMessage.user_id == self.uid, m.ChatMessage.role == "assistant")
                              .order_by(m.ChatMessage.id.desc()))
        last = next((r for r in rows if (r.payload or {}).get("conversation_id") == self.conversation_id), None)
        return (last.payload or {}).get("pending") if last else None

    def _log(self, text: str, reply: str) -> None:
        chat = {"conversation_id": self.conversation_id} if self.conversation_id else {}
        self.db.add(m.ChatMessage(user_id=self.uid, role="user", content=text, payload=chat))
        self.db.add(m.ChatMessage(user_id=self.uid, role="assistant", content=reply, payload=chat | {k: v for k, v in self.result.items() if k in ("routine_id", "version_id", "parser", "pending")}))
        self.db.commit()

    def _target_routine(self) -> m.GeneratedRoutine | None:
        if self.routine is None:
            self.routine = self.db.scalar(
                select(m.GeneratedRoutine)
                .where(m.GeneratedRoutine.academic_session_id == self.sess.id, m.GeneratedRoutine.status != "archived")
                .order_by(m.GeneratedRoutine.id.desc())
            )
        return self.routine

    # ---------------------------------------------------------------- dispatch
    def _dispatch(self, a: dict):
        if a.get("day") and parse_day(a["day"]) is None:
            raise rs.RoutineError("Unknown day. Please use a weekday name.", 422)
        for field in ("start", "end", "time"):
            if a.get(field) and parse_time(a[field]) is None:
                raise rs.RoutineError("That is not a valid time. Use HH:MM or a time such as 3 PM.", 422)
        t = a["type"]
        if t == "generate":
            return self._generate(a), False, set(), set()
        if t == "add_constraint":
            return self._add_constraint(a)
        if t == "add_break":
            return self._add_break(a)
        if t == "move_class":
            return self._move(a), False, set(), set()
        if t == "regenerate":
            return "", True, set(), set()
        if t == "remove_constraint":
            c = self.db.get(m.SchedulingConstraint, a.get("constraint_id") or -1)
            if not c:
                return f"I couldn't find rule #{a.get('constraint_id')}.", False, set(), set()
            c.is_active = False
            self.result["actions"].append({"type": "remove_constraint", "id": c.id})
            return f"Removed rule #{c.id}: {c.description}.", True, set(), set()
        if t == "list_constraints":
            rows = list(self.db.scalars(select(m.SchedulingConstraint).where(m.SchedulingConstraint.is_active.is_(True)).order_by(m.SchedulingConstraint.id)))
            if not rows:
                return "There are no custom scheduling rules yet.", False, set(), set()
            return "Active rules:\n" + "\n".join(f"- #{c.id} {c.description}" for c in rows), False, set(), set()
        if t == "explain":
            return self._explain(), False, set(), set()
        if t == "batch_summary":
            batches = self.cat.batches
            lines = [f"**{len(batches)} batches** with **{sum(b.student_count for b in batches)} students**"]
            for batch in sorted(batches, key=lambda b: b.code):
                sections = ", ".join(f"{s.name} ({s.student_count})" for s in batch.sections)
                lines.append(f"- Batch {batch.code}: {batch.student_count} students" + (f" · {sections}" if sections else ""))
            return "\n".join(lines), False, set(), set()
        examples = ["List rooms", "Set room #1 capacity to 60", "Create course CS101 named Programming", "List faculty", "List courses", "List batches", "List rules", "Explain the conflicts"]
        if self.cat.batches:
            code = min(b.code for b in self.cat.batches)
            examples.extend([f"Generate one routine for batch {code}", f"Batch {code} should not have classes after 3 PM"])
        return "I can help with scheduling. Try one of these requests:\n- " + "\n- ".join(examples), False, set(), set()

    # ---------------------------------------------------------------- actions
    def _generate(self, a: dict) -> str:
        codes = a.get("batches") or []
        batch_ids, unknown = [], []
        for c in codes:
            b = self.cat.batch(c)
            (batch_ids.append(b.id) if b else unknown.append(c))
        if unknown:
            return f"⚠️ Unknown batch(es): {', '.join(unknown)}. Known batches: {', '.join(b.code for b in self.cat.batches)}."
        n = a.get("count") or 4
        strategies = list(STRATEGIES)[: max(1, min(4, n))]
        limit = self.time_limit
        if limit is None and len(batch_ids or self.cat.batches) >= 8:
            limit = max(20, get_settings().solver_time_limit)
        out = rs.generate_options(self.db, user_id=self.uid, batch_ids=batch_ids or None,
                                  strategies=strategies, time_limit=limit, name_prefix="Assistant routine")
        self.result["run_key"] = out["run_key"]
        self.result["options"] = out["options"]
        scope = ", ".join(codes) if codes else "all batches"
        if not out["options"] or not out["feasible"]:
            self.result["diagnostics"] = out["diagnostics"]
            return self._diag_text(out["diagnostics"], prefix=f"I couldn't build a conflict-free routine for {scope}.")
        first = out["options"][0]
        self.routine = self.db.get(m.GeneratedRoutine, first["routine_id"])
        self.result["routine_id"], self.result["version_id"] = first["routine_id"], first["version_id"]
        lines = [f"✅ Generated {len(out['options'])} validated routine option(s) for {scope}:"]
        for o in out["options"]:
            mt = o["metrics"]
            status = "conflict-free" if o["is_valid"] else f"{mt['total_conflicts']} conflicts"
            lines.append(
                f"- **{o['strategy_label']}** — {status}; room utilisation {mt['room_utilization']}%, avg student idle {mt['avg_student_idle_hours_per_week']}h/week, preferences met {mt['preference_satisfaction']}%"
            )
        return "\n".join(lines)

    def _add_constraint(self, a: dict):
        kind = a.get("constraint_kind")
        day = parse_day(a.get("day")) if a.get("day") else None
        created: list[m.SchedulingConstraint] = []
        fac_ids: set[int] = set()
        batch_ids: set[int] = set()
        if kind == "faculty_unavailable":
            f = self.cat.find_faculty(a.get("faculty"))
            if not f:
                return f"⚠️ I couldn't identify the faculty member \"{a.get('faculty')}\".", False, set(), set()
            if day is None and not (a.get("start") or a.get("end")):
                return f"⚠️ When is {f.name} unavailable? Please name a day or time.", False, set(), set()
            st, en = parse_time(a.get("start")) or a.get("start"), parse_time(a.get("end")) or a.get("end")
            when = (DAY_NAMES[day] if day is not None else "every day") + (f" {st or self.sess.day_start}-{en or self.sess.day_end}" if st or en else "")
            created.append(self._constraint(kind, {"faculty_id": f.id, "day": day, "start": st, "end": en}, f"{f.name} unavailable {when}"))
            fac_ids.add(f.id)
        elif kind in ("batch_no_class_after", "batch_no_class_before", "batch_day_off", "max_daily_hours_batch"):
            bs = [self.cat.batch(c) for c in a.get("batches") or []]
            if not bs or None in bs:
                return f"⚠️ Please name valid batch codes ({', '.join(b.code for b in self.cat.batches)}).", False, set(), set()
            for b in bs:
                if kind == "batch_day_off":
                    if day is None:
                        return "⚠️ Which day should be off?", False, set(), set()
                    created.append(self._constraint(kind, {"batch_id": b.id, "day": day}, f"Batch {b.code} has no classes on {DAY_NAMES[day]}"))
                elif kind == "max_daily_hours_batch":
                    created.append(self._constraint(kind, {"batch_id": b.id, "hours": a.get("hours") or 5}, f"Batch {b.code} at most {a.get('hours') or 5}h per day"))
                else:
                    tm = parse_time(a.get("time")) or a.get("time")
                    if not tm or not re.match(r"^\d{2}:\d{2}$", tm):
                        return "⚠️ Please give a time, e.g. 3 PM.", False, set(), set()
                    word = "after" if kind == "batch_no_class_after" else "before"
                    created.append(self._constraint(kind, {"batch_id": b.id, "time": tm}, f"Batch {b.code} has no classes {word} {_ampm(tm)}"))
                batch_ids.add(b.id)
        elif kind in ("pin_course_day", "avoid_course_day"):
            return self._move(a) if kind == "pin_course_day" else self._avoid(a, day)
        elif kind == "room_unavailable":
            r = self.cat.room(a.get("room"))
            if not r:
                return f"⚠️ Unknown room \"{a.get('room')}\".", False, set(), set()
            st, en = parse_time(a.get("start")), parse_time(a.get("end"))
            created.append(self._constraint(kind, {"room_id": r.id, "day": day, "start": st, "end": en}, f"Room {r.number} unavailable {DAY_NAMES[day] if day is not None else 'all week'}" + (f" {st or ''}-{en or ''}" if st or en else "")))
        else:
            return "⚠️ I didn't understand which rule to add.", False, set(), set()
        self.db.flush()
        self.result["constraints"] += [{"id": c.id, "description": c.description} for c in created]
        self.result["actions"].append({"type": "add_constraint", "ids": [c.id for c in created]})
        return "📌 Added rule(s): " + "; ".join(f"#{c.id} {c.description}" for c in created) + ".", True, fac_ids, batch_ids

    def _avoid(self, a: dict, day):
        b = self.cat.batch(a["batches"][0]) if a.get("batches") else None
        if a.get("batches") and b is None:
            raise rs.RoutineError("Unknown batch. Check the batch code.", 422)
        ca = self.cat.assignment(a.get("course"), b)
        if not ca or day is None:
            return "⚠️ Please name the course, batch and day.", False, set(), set()
        c = self._constraint("avoid_course_day", {"course_assignment_id": ca.id, "day": day}, f"{ca.course.code} ({ca.batch.code}) not on {DAY_NAMES[day]}")
        self.db.flush()
        return f"📌 Added rule #{c.id}: {c.description}.", True, set(), {ca.batch_id}

    def _constraint(self, kind: str, params: dict, desc: str) -> m.SchedulingConstraint:
        error = constraint_error(kind, params)
        if error:
            raise rs.RoutineError(error, 422)
        c = m.SchedulingConstraint(academic_session_id=self.sess.id, ctype=kind, params=params, description=desc, source="assistant")
        self.db.add(c)
        return c

    def _add_break(self, a: dict):
        minutes = int(a.get("duration_minutes") or 30)
        day = parse_day(a.get("day")) if a.get("day") else None
        codes = a.get("batches") or []
        batches = [self.cat.batch(c) for c in codes]
        if None in batches:
            return f"⚠️ Unknown batch in: {', '.join(codes)}. Known batches: {', '.join(b.code for b in self.cat.batches)}.", False, set(), set()
        start = None
        if a.get("start"):
            start = parse_time(a["start"])
            if not start:
                return f"⚠️ \"{a['start']}\" is not a valid time.", False, set(), set()
        if not start:
            start = self._best_break_time(minutes)
        end = to_hhmm(to_min(start) + minutes)
        days = [day] if day is not None else None
        when = f" on {DAY_NAMES[day]}" if day is not None else " on every working day"
        ids = []
        for batch in batches or [None]:
            params = {"start": start, "end": end, "days": days, "label": "Break"}
            if batch:
                params["batch_id"] = batch.id
            who = f" for batch {batch.code}" if batch else ""
            c = self._constraint("extra_break", params, f"Break {start}-{end}{who}{when}")
            self.db.flush()
            self.result["constraints"].append({"id": c.id, "description": c.description})
            ids.append(c.id)
        self.result["actions"] += [{"type": "add_break", "id": i} for i in ids]
        whom = f" for batch {', '.join(b.code for b in batches)}" if batches else ""
        rules = ", ".join(f"#{i}" for i in ids)
        return f"☕ Added a {minutes}-minute break {start}–{end}{whom}{when} (rule {rules}).", True, set(), {b.id for b in batches}

    def _best_break_time(self, minutes: int) -> str:
        """Deterministically choose the least disruptive window between 10:00 and 16:00."""
        sess = self.sess
        step = sess.slot_minutes
        existing = [(to_min(b["start"]), to_min(b["end"])) for b in sess.breaks or []]
        existing += [
            (to_min(c.params["start"]), to_min(c.params["end"]))
            for c in self.db.scalars(select(m.SchedulingConstraint).where(m.SchedulingConstraint.ctype == "extra_break", m.SchedulingConstraint.is_active.is_(True)))
        ]
        busy: list[tuple[int, int]] = []
        r = self._target_routine()
        if r and r.versions:
            v = rs.latest_version(r)
            busy = [(to_min(c.start_time), to_min(c.end_time)) for c in v.classes]
        best = None
        for st in range(max(to_min(sess.day_start), 600), min(to_min(sess.day_end), 960) - minutes + 1, step):
            en = st + minutes
            if any(not (en <= a or st >= b) or en == a or st == b for a, b in existing):
                continue  # overlapping or merely extending an existing break
            clash = sum(1 for a, b in busy if a < en and st < b)
            score = (clash, abs(st - 630))  # prefer a mid-morning break when equal
            if best is None or score < best[0]:
                best = (score, st)
        return to_hhmm(best[1] if best else 630)

    def _move(self, a: dict) -> str:
        b = self.cat.batch(a["batches"][0]) if a.get("batches") else None
        if a.get("batches") and b is None:
            raise rs.RoutineError("Unknown batch. Check the batch code.", 422)
        ca = self.cat.assignment(a.get("course"), b)
        day = parse_day(a.get("day"))
        if ca is None:
            return f"⚠️ I couldn't find course \"{a.get('course')}\"" + (f" for batch {b.code}" if b else "") + "."
        if day is None:
            return "⚠️ Which day should it move to?"
        start = parse_time(a.get("start")) if a.get("start") else None
        r = self._target_routine()
        label = f"{ca.course.code} {ca.course.name} ({ca.batch.code})"
        if r is not None:
            v = rs.latest_version(r)
            cls = next((x for x in v.classes if x.course_assignment_id == ca.id and x.session_index == 0), None)
            if cls is None:
                return f"⚠️ {label} is not part of routine \"{r.name}\"."
        # Persist the wish as a rule so future regenerations keep it.
        c = self._constraint("pin_course_day", {"course_assignment_id": ca.id, "day": day, "start": start, "session_index": 0}, f"{label} on {DAY_NAMES[day]}" + (f" from {start}" if start else ""))
        self.db.flush()
        self.result["constraints"].append({"id": c.id, "description": c.description})
        if r is None:
            return f"📌 Saved: {label} will be placed on {DAY_NAMES[day]} in the next generated routine."
        # 1) direct move into a free, valid slot on that day (no other class moves)
        problem = rs.problem_for(self.db, r, v)
        options = [o for o in rs.suggest_slots(problem, rs.placements_of(v), (ca.id, 0), limit=200) if o["day"] == day]
        if start:
            exact = [o for o in options if o["start_time"] == start]
            options = exact or []
        if options:
            o = options[0]
            summary = rs.apply_edit(self.db, r, v, cls.id, user_id=self.uid, day=o["day"], start_slot=o["start_slot"], room_id=o["room_id"])
            self.result.update(routine_id=r.id, version_id=summary["version_id"])
            return f"✅ Moved {label} to {o['day_name']} {o['start_time']}–{o['end_time']} in room {o['room_number']} (v{summary['version_no']}, conflict-free: {'yes' if summary['is_valid'] else 'no'})."
        # 2) re-solve with the pin (other classes may shift)
        out = rs.regenerate(self.db, r, user_id=self.uid, mode="partial", affected_batches=[ca.batch_id], note=f"Assistant: move {label} to {DAY_NAMES[day]}", time_limit=self.time_limit)
        if out["ok"]:
            vv = out["version"]
            self.result.update(routine_id=r.id, version_id=vv["version_id"])
            return f"✅ No free slot existed, so I re-solved ({out['mode']}): {label} is now on {DAY_NAMES[day]}; {out['moved']} class(es) moved. New version v{vv['version_no']} is {'conflict-free' if vv['is_valid'] else 'NOT valid'}."
        c.is_active = False
        self.result["diagnostics"] = out["diagnostics"]
        return self._diag_text(out["diagnostics"], prefix=f"❌ {label} cannot be moved to {DAY_NAMES[day]} without breaking mandatory rules. The rule was not kept.")

    def _regenerate(self, fac: set[int], batches: set[int]) -> str:
        r = self._target_routine()
        if r is None:
            return "ℹ️ The rule is saved and will apply to the next generated routine."
        out = rs.regenerate(self.db, r, user_id=self.uid, mode="partial", affected_faculty=sorted(fac), affected_batches=sorted(batches), time_limit=self.time_limit)
        if out["ok"]:
            v = out["version"]
            self.result.update(routine_id=r.id, version_id=v["version_id"])
            return (
                f"🔄 Updated \"{r.name}\" → v{v['version_no']} ({out['mode']} regeneration, {out['moved']} class(es) moved). "
                + ("✅ Conflict-free." if v["is_valid"] else f"⚠️ {len(v['conflicts'])} conflict(s) remain.")
            )
        # impossible → roll back the rules created in this request, explain
        for c in self.result["constraints"]:
            row = self.db.get(m.SchedulingConstraint, c["id"])
            if row:
                row.is_active = False
        self.result["diagnostics"] = out["diagnostics"]
        return self._diag_text(out["diagnostics"], prefix="❌ That request is impossible without violating mandatory constraints, so I did not apply it (the new rule was deactivated).")

    def _explain(self) -> str:
        r = self._target_routine()
        if r is None:
            return "There is no routine yet. Ask me to generate one."
        s = rs.revalidate(self.db, r)
        if s["is_valid"]:
            return f"✅ \"{r.name}\" v{s['version_no']} satisfies every mandatory constraint."
        lines = [f"\"{r.name}\" v{s['version_no']} has {len(s['conflicts'])} conflict(s):"] + [f"- **{c['title']}**: {c['message']}" for c in s["conflicts"][:12]]
        text = "\n".join(lines)
        nice = llm_explain(text, {"conflicts": s["conflicts"][:20]})
        return nice or text

    def _diag_text(self, diag: dict | None, prefix: str) -> str:
        if not diag:
            return prefix
        lines = [prefix, f"**Diagnosis:** {diag['summary']}"]
        for i in diag.get("issues", [])[:6]:
            lines.append(f"- {i['bottleneck']}")
            for f in i.get("fixes", [])[:3]:
                lines.append(f"  - Fix: {f}")
        text = "\n".join(lines)
        nice = llm_explain(text, diag)
        return text + ("\n\n" + nice if nice else "")


def _ampm(hhmm: str) -> str:
    h, mi = map(int, hhmm.split(":"))
    return f"{(h - 1) % 12 + 1}:{mi:02d} {'PM' if h >= 12 else 'AM'}"
