"""At most 3 hours of classes in a row for a batch/section, then a 1.5 hour break."""
from __future__ import annotations

from collections import defaultdict

from app.scheduler.builder import build_problem, current_session
from app.scheduler.problem import Placement
from app.scheduler.solver import solve
from app.scheduler.validator import validate


def _longest_runs(problem, placements):
    """(group, day) -> list of occupied slots."""
    occ = defaultdict(set)
    for p in placements:
        for gk in problem.session(p.key).groups:
            occ[(gk, p.day)].update(p.slots)
    return occ


def test_generated_routines_respect_max_continuous_and_rest(db):
    p = build_problem(db, current_session(db))
    L, R = p.grid.max_continuous_slots, p.grid.min_rest_slots
    assert (L, R) == (6, 3)  # 3h in a row, then 1.5h with 30-minute slots
    for strategy in ("balanced", "min_gaps"):
        res = solve(p, strategy, time_limit=30)
        assert res.ok
        assert not [c for c in validate(p, res.placements) if c.type == "CONTINUOUS_CLASSES"]
        for (gk, day), slots in _longest_runs(p, res.placements).items():
            for w in range(p.grid.slots_per_day):
                assert len([k for k in range(w, w + L + R) if k in slots]) <= L, (strategy, gk, day, sorted(slots))


def test_validator_flags_more_than_three_hours_without_a_break(db):
    p = build_problem(db, current_session(db))
    res = solve(p, "balanced", time_limit=30)
    assert res.ok
    # pick one student group and stack 3.5h+ of its classes back to back on a day
    by_group = defaultdict(list)
    for pl in res.placements:
        for gk in p.session(pl.key).groups:
            by_group[gk].append(pl)
    gk, pls = max(by_group.items(), key=lambda kv: sum(x.length for x in kv[1]))
    stacked, t = [], 0
    for pl in sorted(pls, key=lambda x: x.length):
        if t > p.grid.max_continuous_slots:
            break
        stacked.append(Placement(pl.ca_id, pl.index, p.grid.working_days[0], t, pl.length, pl.room_id))
        t += pl.length
    assert t > p.grid.max_continuous_slots
    keys = {x.key for x in stacked}
    moved = [x for x in res.placements if x.key not in keys] + stacked
    found = [c for c in validate(p, moved) if c.type == "CONTINUOUS_CLASSES"]
    assert found and "in a row" in found[0].message


def test_rest_rule_can_be_switched_off(db, client, admin):
    sess = client.get("/api/academic-sessions", headers=admin).json()[0]
    r = client.put(f"/api/academic-sessions/{sess['id']}", json={**sess, "min_rest_minutes": 0}, headers=admin)
    assert r.status_code == 200, r.text
    db.expire_all()
    p = build_problem(db, current_session(db))
    assert p.grid.min_rest_slots == 0
    assert not any(g.continuous_limit for g in p.groups)
