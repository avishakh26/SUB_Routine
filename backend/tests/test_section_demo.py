import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m
from app.db import Base, make_engine
from app.seed import seed
from app.services.routines import generate_options


@pytest.fixture
def demo():
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine, autoflush=False) as db:
        seed(db, sections=True)
        yield db
    engine.dispose()


def test_demo_enrollment_and_repeat_seed(demo):
    seed(demo, sections=True)
    batches = demo.scalars(select(m.Batch).order_by(m.Batch.code)).all()
    assert [b.code for b in batches] == [str(i) for i in range(81, 89)]
    assert [b.student_count for b in batches] == [32, 56, 99, 36, 75, 48, 90, 64]
    for batch in batches:
        assert "".join(s.name for s in batch.sections) == ("ABC" if batch.code == "87" else "AB")
        assert sum(s.student_count for s in batch.sections) == batch.student_count
        assignments = demo.scalars(select(m.CourseAssignment).filter_by(batch_id=batch.id)).all()
        assert len(assignments) == 2 + len(batch.sections)
        assert sorted(a.section_ids for a in assignments if a.section_ids) == sorted(
            [s.id] for s in batch.sections
        )


@pytest.mark.parametrize("codes, expected", [(["87"], 7), (["81", "83"], 12), (None, 49)])
def test_demo_generation(demo, codes, expected):
    ids = demo.scalars(select(m.Batch.id).where(m.Batch.code.in_(codes))).all() if codes else None
    result = generate_options(demo, user_id=None, batch_ids=ids, strategies=["balanced"], time_limit=8)
    assert result["feasible"], result["diagnostics"]
    option, = result["options"]
    assert option["is_valid"]
    assert option["metrics"]["classes_scheduled"] == expected
    assert option["metrics"]["total_conflicts"] == 0


def test_large_batch_requires_lecture_hall(demo):
    batch = demo.scalars(select(m.Batch).filter_by(code="83")).one()
    demo.scalars(select(m.Room).filter_by(number="502")).one().is_active = False
    demo.flush()
    result = generate_options(demo, user_id=None, batch_ids=[batch.id], strategies=["balanced"])
    assert not result["feasible"]
    assert not result["options"]
