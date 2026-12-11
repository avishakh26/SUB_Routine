from __future__ import annotations

from sqlalchemy import delete
from sqlalchemy.orm import Session

from .. import models as m
from ..scheduler.builder import build_grid


def rebuild_time_slots(db: Session, sess: m.AcademicSession) -> None:
    """Materialise the slot grid of an academic session into ``time_slots``."""
    db.execute(delete(m.TimeSlot).where(m.TimeSlot.academic_session_id == sess.id))
    grid = build_grid(sess)
    for d in grid.working_days:
        for s in range(grid.slots_per_day):
            db.add(
                m.TimeSlot(
                    academic_session_id=sess.id,
                    day=d,
                    slot_index=s,
                    start_time=grid.slot_start_time(s),
                    end_time=grid.slot_end_time(s),
                    is_break=grid.is_break(d, s),
                    label=grid.break_labels.get((d, s)),
                )
            )
    db.flush()
