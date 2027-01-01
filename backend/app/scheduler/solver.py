"""University-wide master timetable solver (Google OR-Tools CP-SAT).

Model
-----
* For every session s and every structurally possible start t (inside opening hours, not
  crossing a break, not violating a hard group) a boolean ``x[s,t]``; exactly one is true.
* ``y[s,r]`` booleans pick a compatible room (type match + capacity ≥ batch size).
* Interval variables + ``AddNoOverlap`` per faculty, per batch and per room (optional
  intervals keyed by ``y``) forbid every double-booking. Maintenance windows are fixed
  intervals inside the room's no-overlap set.
* Faculty/batch daily caps and "same course on different days" are linear constraints.

Every hard-constraint *group* can alternatively be attached to an assumption literal, which
lets :mod:`diagnostics` extract the minimal set of rules that makes a problem infeasible.

The soft objective is a weighted sum whose weights define the four strategies.
"""
from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field

from ortools.sat.python import cp_model

from ..config import get_settings
from .problem import Group, Placement, Problem, SessionReq

STRATEGIES: dict[str, dict] = {
    "balanced": dict(
        label="Option A: Balanced Schedule",
        description="Spreads each batch's and faculty member's load evenly across the week.",
        w_pref=3, w_balance=30, w_spread=10, w_gap=6, w_fgap=3, w_rooms=2, w_waste=0, w_fbal=12, w_late=2, w_over=25,
    ),
    "min_gaps": dict(
        label="Option B: Minimum Gaps",
        description="Packs classes back-to-back to minimise idle time for students and faculty.",
        w_pref=1, w_balance=3, w_spread=0, w_gap=60, w_fgap=25, w_rooms=1, w_waste=0, w_fbal=2, w_late=2, w_over=15,
    ),
    "max_room_util": dict(
        label="Option C: Maximum Room Utilization",
        description="Concentrates classes into the fewest, best-fitting rooms.",
        w_pref=1, w_balance=3, w_spread=0, w_gap=4, w_fgap=1, w_rooms=400, w_waste=4, w_fbal=1, w_late=1, w_over=15,
    ),
    "faculty_pref": dict(
        label="Option D: Faculty Preference-Based",
        description="Honours faculty and course preferred days and time windows first.",
        w_pref=60, w_balance=4, w_spread=2, w_gap=4, w_fgap=3, w_rooms=1, w_waste=0, w_fbal=4, w_late=1, w_over=15,
    ),
}

STATUS_NAMES = {
    cp_model.OPTIMAL: "OPTIMAL",
    cp_model.FEASIBLE: "FEASIBLE",
    cp_model.INFEASIBLE: "INFEASIBLE",
    cp_model.MODEL_INVALID: "MODEL_INVALID",
    cp_model.UNKNOWN: "UNKNOWN",
}


@dataclass
class SolveResult:
    status: str
    placements: list[Placement] = field(default_factory=list)
    unscheduled: list[tuple[int, int]] = field(default_factory=list)
    objective: float | None = None
    wall_time: float = 0.0
    core: list[str] = field(default_factory=list)  # group keys (assumption mode)

    @property
    def ok(self) -> bool:
        return self.status in ("OPTIMAL", "FEASIBLE")


class ModelBuilder:
    def __init__(
        self,
        problem: Problem,
        *,
        weights: dict | None = None,
        fixed: dict[tuple[int, int], Placement] | None = None,
        hints: dict[tuple[int, int], Placement] | None = None,
        avoid: list[list[Placement]] | None = None,
        allow_partial: bool = False,
        assumption_groups: set[str] | None = None,
        relaxed_groups: set[str] | None = None,
        optimize: bool = True,
        room_limit: int | None = None,
    ) -> None:
        self.p = problem
        self.g = problem.grid
        self.w = weights or STRATEGIES["balanced"]
        self.fixed = fixed or {}
        self.hints = hints or {}
        self.avoid = avoid or []
        self.allow_partial = allow_partial
        self.assumption_groups = assumption_groups or set()
        self.relaxed = relaxed_groups or set()
        self.optimize = optimize
        self.room_limit = room_limit
        self.m = cp_model.CpModel()
        self.lits: dict[str, cp_model.IntVar] = {}
        self.trivially_infeasible: list[tuple[int, int]] = []

    # --------------------------------------------------------------- helpers
    def lit(self, grp: Group):
        """None → group is hard (filter directly); BoolVar → enforced via assumption."""
        if grp.key in self.assumption_groups:
            if grp.key not in self.lits:
                self.lits[grp.key] = self.m.new_bool_var(f"A[{grp.key}]")
            return self.lits[grp.key]
        return None

    def active_groups(self) -> list[Group]:
        return [grp for grp in self.p.groups if grp.key not in self.relaxed]

    def _continuous_limit(self, by_group, lt) -> None:
        """No student group has more than L class slots in any window of L + R slots: at most
        L in a row, and after that R free slots (breaks count) before the next class."""
        g, m = self.g, self.m
        L, R, S = g.max_continuous_slots, g.min_rest_slots, g.slots_per_day
        W = min(S, L + R)
        for sess in by_group.values():
            keys = [s.key for s in sess if s.key in self.x]
            if sum(self.p.session(k).length for k in keys) <= L:
                continue
            for d in g.working_days:
                for w in range(0, max(1, S - W + 1)):
                    terms = []
                    for k in keys:
                        ln = self.p.session(k).length
                        for (dd, st), v in self.x[k].items():
                            if dd != d:
                                continue
                            ov = min(st + ln, w + W) - max(st, w)
                            if ov > 0:
                                terms.append(ov * v)
                    if terms:
                        c = m.add(sum(terms) <= L)
                        if lt is not None:
                            c.only_enforce_if(lt)

    # --------------------------------------------------------------- build
    def build(self) -> None:
        p, g, m = self.p, self.g, self.m
        S = g.slots_per_day
        groups = self.active_groups()
        self.x: dict[tuple, dict[tuple[int, int], cp_model.IntVar]] = {}
        self.present: dict[tuple, object] = {}
        self.start: dict[tuple, cp_model.IntVar] = {}
        self.y: dict[tuple, dict[int, cp_model.IntVar]] = {}
        self.day_expr: dict[tuple, dict[int, list]] = {}
        cost_terms: list = []

        fac_iv: dict[int, list] = defaultdict(list)
        batch_iv: dict[tuple, list] = defaultdict(list)  # per student group (batch, section)
        room_iv: dict[int, list] = defaultdict(list)

        for s in p.sessions:
            k = s.key
            cand = p.structural_starts(s)
            fx = self.fixed.get(k)
            if fx is not None:
                cand = [(d, st) for d, st in cand if d == fx.day and st == fx.start]
            # hard group filtering / assumption implications
            implications: list[tuple[object, tuple[int, int]]] = []
            filtered = []
            for d, st in cand:
                bad = False
                for grp in groups:
                    cells = grp.forbidden.get(k)
                    days = grp.allowed_days.get(k)
                    violates = (cells is not None and any((d, t) in cells for t in range(st, st + s.length))) or (
                        days is not None and d not in days
                    )
                    if violates:
                        lt = self.lit(grp)
                        if lt is None:
                            bad = True
                            break
                        implications.append((lt, (d, st)))
                if not bad:
                    filtered.append((d, st))
            rooms = p.compatible_rooms(s)
            if fx is not None:
                rooms = [r for r in rooms if r.id == fx.room_id]
            if not filtered or not rooms:
                if self.allow_partial:
                    self.present[k] = 0
                    continue
                self.trivially_infeasible.append(k)
                continue

            xs = {ds: m.new_bool_var(f"x{k}{ds}") for ds in filtered}
            self.x[k] = xs
            for lt, ds in implications:
                if ds in xs:
                    m.add(xs[ds] == 0).only_enforce_if(lt)
            if self.allow_partial:
                pres = m.new_bool_var(f"pres{k}")
                m.add(sum(xs.values()) == pres)
                self.present[k] = pres
            else:
                m.add_exactly_one(xs.values())
                pres = 1
                self.present[k] = 1
            values = sorted({g.g(d, st) for d, st in filtered} | ({0} if self.allow_partial else set()))
            stv = m.new_int_var_from_domain(cp_model.Domain.from_values(values), f"start{k}")
            m.add(stv == sum(g.g(d, st) * v for (d, st), v in xs.items()))
            self.start[k] = stv
            de: dict[int, list] = defaultdict(list)
            for (d, st), v in xs.items():
                de[d].append(v)
            self.day_expr[k] = de

            if isinstance(pres, int):
                iv = m.new_fixed_size_interval_var(stv, s.length, f"iv{k}")
            else:
                iv = m.new_optional_fixed_size_interval_var(stv, s.length, pres, f"iv{k}")
            fac_iv[s.faculty_id].append(iv)
            for gk in s.groups:  # each student group (section) attending this class
                batch_iv[gk].append(iv)

            ys = {r.id: m.new_bool_var(f"y{k}r{r.id}") for r in rooms}
            self.y[k] = ys
            m.add(sum(ys.values()) == pres)
            for rid, yv in ys.items():
                room_iv[rid].append(m.new_optional_fixed_size_interval_var(stv, s.length, yv, f"riv{k}r{rid}"))

            # hints
            h = self.hints.get(k)
            if h is not None and (h.day, h.start) in xs:
                for ds, v in xs.items():
                    m.add_hint(v, 1 if ds == (h.day, h.start) else 0)
                if h.room_id in ys:
                    for rid, yv in ys.items():
                        m.add_hint(yv, 1 if rid == h.room_id else 0)
            if fx is not None and fx.room_id in ys:
                m.add(ys[fx.room_id] == 1)

            # per-start soft costs
            if self.optimize:
                f = p.faculty[s.faculty_id]
                late_from = int(S * 0.75)
                for (d, st), v in xs.items():
                    c = 0
                    if s.pref_days and d not in s.pref_days:
                        c += 2 * self.w["w_pref"]
                    if s.pref_slots and not all(t in s.pref_slots for t in range(st, st + s.length)):
                        c += 2 * self.w["w_pref"]
                    if f.pref_days and d not in f.pref_days:
                        c += self.w["w_pref"]
                    if f.pref_slots and not all(t in f.pref_slots for t in range(st, st + s.length)):
                        c += self.w["w_pref"]
                    if st + s.length > late_from:
                        c += self.w["w_late"] * (st + s.length - late_from)
                    if c:
                        cost_terms.append(c * v)
                if self.allow_partial:
                    cost_terms.append(100000 * (1 - pres))

        # Closures may overlap one another. Only teaching intervals consume a room.
        blocked: dict[tuple[int, int], set[int]] = defaultdict(set)
        for grp in groups:
            for rid, d, slots in grp.room_blocks:
                if rid not in p.rooms:
                    continue
                lt = self.lit(grp)
                if lt is None:
                    blocked[rid, d].update(slots)
                    continue
                # Keep diagnostic assumptions independent even for identical windows.
                for k, ys in self.y.items():
                    if rid not in ys:
                        continue
                    length = p.session(k).length
                    hits = [v for (day, st), v in self.x[k].items()
                            if day == d and not slots.isdisjoint(range(st, st + length))]
                    if hits:
                        m.add(sum(hits) + ys[rid] <= 1).only_enforce_if(lt)
        for (rid, d), slots in blocked.items():
            for a, b in _runs(slots):
                room_iv[rid].append(m.new_fixed_size_interval_var(g.g(d, a), b - a, f"blk{rid}_{d}_{a}"))

        for ivs in list(fac_iv.values()) + list(batch_iv.values()) + list(room_iv.values()):
            if len(ivs) > 1:
                m.add_no_overlap(ivs)

        # ---- load expressions
        def load(sessions: list[SessionReq], d: int):
            return sum(s.length * v for s in sessions if s.key in self.day_expr for v in self.day_expr[s.key].get(d, []))

        by_fac = p.faculty_sessions()
        by_batch = p.group_sessions()
        for grp in groups:
            lt = self.lit(grp)
            if grp.daily_cap:
                fid, cap = grp.daily_cap
                for d in g.working_days:
                    c = m.add(load(by_fac.get(fid, []), d) <= cap)
                    if lt is not None:
                        c.only_enforce_if(lt)
            if grp.batch_daily_cap:
                bid, cap = grp.batch_daily_cap
                for gk in [x for x in by_batch if x[0] == bid]:
                    for d in g.working_days:
                        c = m.add(load(by_batch[gk], d) <= cap)
                        if lt is not None:
                            c.only_enforce_if(lt)
            if grp.continuous_limit:
                self._continuous_limit(by_batch, lt)
            if grp.distinct_days_ca is not None:
                keys = [s.key for s in p.sessions if s.ca_id == grp.distinct_days_ca and s.key in self.day_expr]
                for d in g.working_days:
                    terms = [v for k in keys for v in self.day_expr[k].get(d, [])]
                    if len(terms) > 1:
                        c = m.add(sum(terms) <= 1)
                        if lt is not None:
                            c.only_enforce_if(lt)

        # ---- diversity w.r.t. previous alternatives
        for prev in self.avoid:
            same = [self.x[pl.key][(pl.day, pl.start)] for pl in prev if pl.key in self.x and (pl.day, pl.start) in self.x[pl.key]]
            if len(same) >= 4:
                m.add(sum(same) <= len(same) - max(2, len(same) // 5))

        if not self.optimize:
            return

        # ---- soft objective: balance, gaps, overload, faculty balance, rooms
        W = self.w
        for gk, sess in by_batch.items():
            if not any(s.key in self.day_expr for s in sess):
                continue
            bid = f"{gk[0]}_{gk[1]}"
            mx = m.new_int_var(0, S, f"bmax{bid}")
            mn = m.new_int_var(0, S, f"bmin{bid}")
            thresh = min(S, 2 * g.max_continuous_slots - 2)  # e.g. 5h of a 6h window
            for d in g.working_days:
                L = load(sess, d)
                m.add(mx >= L)
                m.add(mn <= L)
                if W["w_over"]:
                    ov = m.new_int_var(0, S, f"bov{bid}{d}")
                    m.add(ov >= L - thresh)
                    cost_terms.append(W["w_over"] * ov)
                if W["w_gap"]:
                    cost_terms.append(W["w_gap"] * self._gap_var(f"b{bid}", sess, d, L))
            cost_terms.append(W["w_balance"] * mx)
            if W.get("w_spread"):
                cost_terms.append(W["w_spread"] * (mx - mn))
        for fid, sess in by_fac.items():
            if not any(s.key in self.day_expr for s in sess):
                continue
            fmx = m.new_int_var(0, S, f"fmax{fid}")
            for d in g.working_days:
                L = load(sess, d)
                m.add(fmx >= L)
                if W["w_fgap"] and len(sess) > 1:
                    cost_terms.append(W["w_fgap"] * self._gap_var(f"f{fid}", sess, d, L))
            cost_terms.append(W["w_fbal"] * fmx)
        if W["w_rooms"] or W["w_waste"] or self.room_limit is not None:
            used: dict[int, cp_model.IntVar] = {}
            for k, ys in self.y.items():
                s = p.session(k)
                size = s.size
                for rid, yv in ys.items():
                    if rid not in used:
                        used[rid] = m.new_bool_var(f"used{rid}")
                    m.add_implication(yv, used[rid])
                    if W["w_waste"]:
                        waste = max(0, p.rooms[rid].capacity - size)
                        cost_terms.append(W["w_waste"] * (waste // 5) * yv)
            cost_terms.append(W["w_rooms"] * sum(used.values()))
            if self.room_limit is not None:
                m.add(sum(used.values()) <= self.room_limit)
        if cost_terms:
            m.minimize(sum(cost_terms))

    def _gap_var(self, tag: str, sess: list[SessionReq], d: int, load_expr):
        """Idle slots between the first and last class of the day (breaks excluded)."""
        m, g = self.m, self.g
        S = g.slots_per_day
        lo, hi = g.g(d, 0), g.g(d, S)
        first = m.new_int_var(lo, hi, f"first{tag}{d}")
        last = m.new_int_var(lo, hi, f"last{tag}{d}")
        m.add(last >= first)
        any_cls = False
        for s in sess:
            if s.key not in self.day_expr:
                continue
            for v in self.day_expr[s.key].get(d, []):
                any_cls = True
                break
            dv = self.day_expr[s.key].get(d)
            if not dv:
                continue
            on = m.new_bool_var(f"on{tag}{s.key}{d}")
            m.add(sum(dv) == on)
            m.add(first <= self.start[s.key]).only_enforce_if(on)
            m.add(last >= self.start[s.key] + s.length).only_enforce_if(on)
        gap = m.new_int_var(0, S, f"gap{tag}{d}")
        if not any_cls:
            return gap
        expr = last - first - load_expr
        for a, b in g.break_runs(d):
            spans = m.new_bool_var(f"spans{tag}{d}{a}")
            m.add(first <= g.g(d, a)).only_enforce_if(spans)
            m.add(last >= g.g(d, b)).only_enforce_if(spans)
            expr = expr - (b - a) * spans
        m.add(gap >= expr)
        return gap

    # --------------------------------------------------------------- solve
    def solve(self, time_limit: float | None = None, workers: int | None = None) -> SolveResult:
        st = get_settings()
        t0 = time.time()
        if self.trivially_infeasible and not self.assumption_groups:
            return SolveResult(status="INFEASIBLE", unscheduled=list(self.trivially_infeasible), wall_time=0.0)
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = time_limit or st.solver_time_limit
        # On short runs presolve can exhaust the budget before finding a placement.
        if self.optimize and solver.parameters.max_time_in_seconds <= 5:
            solver.parameters.cp_model_presolve = False
        solver.parameters.num_workers = workers or st.solver_workers
        solver.parameters.random_seed = 7  # deterministic
        if self.lits:
            self.m.add_assumptions(list(self.lits.values()))
        status = solver.solve(self.m)
        name = STATUS_NAMES.get(status, str(status))
        res = SolveResult(status=name, wall_time=time.time() - t0)
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            res.objective = solver.objective_value if self.optimize else 0.0
            for s in self.p.sessions:
                k = s.key
                if k not in self.x:
                    res.unscheduled.append(k)
                    continue
                chosen = [ds for ds, v in self.x[k].items() if solver.boolean_value(v)]
                if not chosen:
                    res.unscheduled.append(k)
                    continue
                d, stt = chosen[0]
                rid = next(r for r, v in self.y[k].items() if solver.boolean_value(v))
                res.placements.append(
                    Placement(ca_id=s.ca_id, index=s.index, day=d, start=stt, length=s.length, room_id=rid, locked=k in self.fixed and self.fixed[k].locked)
                )
        elif status == cp_model.INFEASIBLE and self.lits:
            inv = {v.index: key for key, v in self.lits.items()}
            res.core = [inv[i] for i in solver.sufficient_assumptions_for_infeasibility() if i in inv]
        return res


def _runs(slots: set[int]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for s in sorted(slots):
        if out and out[-1][1] == s:
            out[-1] = (out[-1][0], s + 1)
        else:
            out.append((s, s + 1))
    return out


def solve(
    problem: Problem,
    strategy: str = "balanced",
    *,
    fixed: dict | None = None,
    hints: dict | None = None,
    avoid: list[list[Placement]] | None = None,
    allow_partial: bool = False,
    time_limit: float | None = None,
    room_limit: int | None = None,
) -> SolveResult:
    mb = ModelBuilder(
        problem,
        weights=STRATEGIES[strategy],
        room_limit=room_limit,
        fixed=fixed,
        hints=hints,
        avoid=avoid,
        allow_partial=allow_partial,
    )
    mb.build()
    return mb.solve(time_limit=time_limit)
