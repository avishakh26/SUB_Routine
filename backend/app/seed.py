"""Realistic multi-batch seed data (CSE + EEE, shared faculty and rooms).

Run:  python -m app.seed            (idempotent: skips if data exists)
      python -m app.seed --sections (batches 81-88 on an empty database)
      python -m app.seed --reset    (drops and recreates every table first)
"""
from __future__ import annotations

import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .auth import hash_password
from .db import Base, SessionLocal, engine, init_db
from .services.timeslots import rebuild_time_slots

SUN, MON, TUE, WED, THU = 6, 0, 1, 2, 3


def seed(db: Session, *, sections: bool = False) -> None:
    if db.scalar(select(m.User).limit(1)):
        return
    cse = m.Department(code="CSE", name="Computer Science & Engineering")
    eee = m.Department(code="EEE", name="Electrical & Electronic Engineering")
    db.add_all([cse, eee])
    db.flush()

    db.add_all(
        [
            m.User(email="admin@routine.local", full_name="Routine Admin", password_hash=hash_password("Admin@123"), role="admin"),
            m.User(email="committee@routine.local", full_name="Committee Member", password_hash=hash_password("Committee@123"), role="committee", department_id=cse.id),
            m.User(email="viewer@routine.local", full_name="Faculty Viewer", password_hash=hash_password("Viewer@123"), role="viewer"),
        ]
    )

    sess = m.AcademicSession(
        name="Fall 2026",
        is_current=True,
        working_days=[SUN, MON, TUE, WED, THU],
        day_start="08:30",
        day_end="17:00",
        slot_minutes=30,
        breaks=[{"label": "Lunch & Prayer", "start": "13:00", "end": "14:00", "days": None}],
        max_continuous_minutes=180,
        min_rest_minutes=90,
    )
    db.add(sess)
    db.flush()
    sem_l2 = m.Semester(academic_session_id=sess.id, name="Level 2 - Term 1", level=2)
    sem_l3 = m.Semester(academic_session_id=sess.id, name="Level 3 - Term 1", level=3)
    sem_l4 = m.Semester(academic_session_id=sess.id, name="Level 4 - Term 1", level=4)
    db.add_all([sem_l2, sem_l3, sem_l4])
    db.flush()
    rebuild_time_slots(db, sess)

    # ---------------------------------------------------------------- room types & rooms
    rt = {
        name: m.RoomType(name=name, is_lab=is_lab)
        for name, is_lab in [
            ("Classroom", False),
            ("Gallery", False),
            ("Computer Lab", True),
            ("Networking Lab", True),
            ("Physics Lab", True),
            ("Electronics Lab", True),
        ]
    }
    db.add_all(rt.values())
    db.flush()
    rooms = [
        ("401", "Classroom 401", 45, "Classroom"),
        ("402", "Classroom 402", 50, "Classroom"),
        ("403", "Classroom 403", 60, "Classroom"),
        ("404", "Classroom 404", 40, "Classroom"),
        ("501", "Gallery 501", 90, "Gallery"),
        ("601", "CSE Lab A", 40, "Computer Lab"),
        ("602", "CSE Lab B", 50, "Computer Lab"),
        ("603", "CSE Lab C", 45, "Computer Lab"),
        ("604", "Networking Lab", 45, "Networking Lab"),
        ("305", "Physics Lab", 50, "Physics Lab"),
        ("306", "Electronics Lab", 40, "Electronics Lab"),
    ]
    if sections:
        rooms.append(("502", "Lecture Hall 502", 100, "Classroom"))
    room_objs = {}
    for num, name, cap, t in rooms:
        r = m.Room(number=num, name=name, capacity=cap, room_type_id=rt[t].id, building="Academic Building 2", department_id=cse.id)
        db.add(r)
        room_objs[num] = r
    db.flush()
    db.add(m.RoomAvailability(room_id=room_objs["403"].id, day=WED, start_time="08:30", end_time="11:00", kind="maintenance", reason="Projector & AC servicing"))

    # ---------------------------------------------------------------- faculty
    fac_rows = [
        ("FX", "Faculty X", cse, 6, 15, {"start": "08:30", "end": "13:00"}),
        ("FY", "Faculty Y", cse, 6, 15, {}),
        ("FZ", "Faculty Z", cse, 6, 15, {"days": [SUN, MON, TUE]}),
        ("FZZ", "Faculty ZZ", cse, 4, 12, {}),
        ("SR", "Dr. Sadia Rahman", cse, 6, 15, {"start": "09:00", "end": "16:00"}),
        ("TH", "Dr. Tanvir Hasan", cse, 6, 15, {}),
        ("NI", "Nusrat Islam", cse, 6, 15, {"days": [MON, TUE, WED]}),
        ("MK", "Dr. Mahbub Kabir", eee, 6, 15, {}),
        ("FA", "Farhana Akter", cse, 5, 12, {}),
        ("RC", "Dr. Rafiq Chowdhury", eee, 6, 15, {}),
        ("LS", "Laila Siddiqua", cse, 4, 9, {}),
    ]
    fac = {}
    for code, name, dept, mxd, mxw, pref in fac_rows:
        f = m.Faculty(code=code, name=name, department_id=dept.id, max_hours_per_day=mxd, max_hours_per_week=mxw, preferences=pref)
        db.add(f)
        fac[code] = f
    db.flush()
    # Faculty ZZ only teaches Sun–Tue; Dr. Mahbub Kabir is away Thursday afternoons.
    for d in (SUN, MON, TUE):
        db.add(m.FacultyAvailability(faculty_id=fac["FZZ"].id, day=d, start_time="08:30", end_time="17:00", kind="available", reason="Part-time"))
    db.add(m.FacultyAvailability(faculty_id=fac["MK"].id, day=THU, start_time="12:00", end_time="17:00", kind="unavailable", reason="Board meeting"))

    # ---------------------------------------------------------------- batches
    batches = {}
    rows = [("881", 40, sem_l4), ("882", 45, sem_l4), ("883", 38, sem_l3), ("884", 50, sem_l2)]
    if sections:
        rows = [
            ("81", 32, sem_l4), ("82", 56, sem_l4), ("83", 99, sem_l3), ("84", 36, sem_l3),
            ("85", 75, sem_l2), ("86", 48, sem_l2), ("87", 90, sem_l2), ("88", 64, sem_l2),
        ]
    for code, size, sem in rows:
        b = m.Batch(code=code, department_id=cse.id, semester_id=sem.id, student_count=size)
        if sections:
            b.unsectioned_count = size
            names = "ABC" if code == "87" else "AB"
            count, remainder = divmod(size, len(names))
            b.sections = [m.Section(name=name, student_count=count + (i < remainder))
                          for i, name in enumerate(names)]
        db.add(b)
        batches[code] = b
    db.flush()

    # ---------------------------------------------------------------- courses & assignments
    def course(code, name, ctype="Theory", room_type=None, dept=cse, sessions=None, minutes=None, credit=3.0):
        lab = ctype == "Lab"
        c = m.Course(
            code=code,
            name=name,
            department_id=dept.id,
            course_type=ctype,
            credit_hours=1.5 if lab else credit,
            weekly_hours=3,
            sessions_per_week=sessions or (1 if lab else 2),
            session_minutes=minutes or (180 if lab else 90),
            required_room_type_id=rt[room_type].id if room_type else None,
        )
        db.add(c)
        return c

    plan = {
        "882": [
            (course("CSE 401", "Artificial Intelligence"), "FX"),
            (course("CSE 402", "Database Systems"), "FY"),
            (course("CSE 403", "Computer Networks"), "FZ"),
            (course("CSE 404", "Software Engineering"), "FZZ"),
            (course("CSE 405", "Database Lab", "Lab", "Computer Lab"), "FY"),
        ],
        "881": [
            (course("CSE 411", "Machine Learning"), "FX"),
            (course("CSE 412", "Compiler Design"), "SR"),
            (course("CSE 413", "Distributed Systems"), "FZ"),
            (course("CSE 414", "Machine Learning Lab", "Lab", "Computer Lab"), "SR"),
            (course("CSE 415", "Computer Networks Lab", "Lab", "Networking Lab"), "FZ"),
        ],
        "883": [
            (course("CSE 301", "Operating Systems"), "TH"),
            (course("CSE 302", "Design & Analysis of Algorithms"), "NI"),
            (course("CSE 303", "Microprocessors & Interfacing"), "MK"),
            (course("CSE 304", "Operating Systems Lab", "Lab", "Computer Lab"), "TH"),
            (course("MAT 301", "Linear Algebra"), "LS"),
        ],
        "884": [
            (course("CSE 201", "Data Structures"), "NI"),
            (course("CSE 202", "Digital Logic Design"), "MK"),
            (course("PHY 201", "Physics II", dept=eee), "RC"),
            (course("PHY 202", "Physics Lab", "Lab", "Physics Lab", dept=eee), "RC"),
            (course("CSE 203", "Data Structures Lab", "Lab", "Computer Lab"), "FA"),
            (course("ENG 201", "Technical Writing", dept=eee), "LS"),
        ],
    }
    db.flush()
    if sections:
        # Two shared lectures and a separate practical for each section.
        courses = {c.code: c for items in plan.values() for c, _ in items}
        teaching = {
            "81": ("CSE 411", "CSE 412", "CSE 414", "FX", "SR"),
            "82": ("CSE 401", "CSE 402", "CSE 405", "FZ", "FY"),
            "83": ("CSE 301", "CSE 302", "CSE 304", "NI", "TH"),
            "84": ("CSE 301", "CSE 303", "CSE 304", "MK", "FX"),
            "85": ("CSE 201", "CSE 202", "CSE 203", "FY", "FA"),
            "86": ("PHY 201", "CSE 202", "PHY 202", "MK", "RC"),
            "87": ("CSE 201", "CSE 202", "CSE 203", "SR", "NI"),
            "88": ("CSE 201", "CSE 202", "CSE 203", "TH", "FZ"),
        }
        for code, (first, second, lab, lecturer, instructor) in teaching.items():
            batch = batches[code]
            for subject in (first, second):
                db.add(m.CourseAssignment(batch=batch, course=courses[subject], faculty=fac[lecturer]))
            for section in batch.sections:
                db.add(m.CourseAssignment(batch=batch, course=courses[lab], faculty=fac[instructor],
                                          section_ids=[section.id]))
        db.commit()
        return
    for bcode, items in plan.items():
        for c, fcode in items:
            db.add(m.CourseAssignment(course_id=c.id, batch_id=batches[bcode].id, faculty_id=fac[fcode].id))
    db.commit()


def main() -> None:
    if "--reset" in sys.argv:
        from . import models  # noqa: F401

        Base.metadata.drop_all(bind=engine)
    init_db()
    with SessionLocal() as db:
        seed(db, sections="--sections" in sys.argv)
    print("Seed complete.")


if __name__ == "__main__":
    main()
