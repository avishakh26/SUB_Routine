"""Branded PDF / Excel export and clean JSON / Excel import of routine data."""
from __future__ import annotations

import io
from html import escape
import re
from functools import lru_cache
from pathlib import Path
from collections import defaultdict
from datetime import datetime

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.graphics.shapes import Drawing, Path as GPath, Rect
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..config import get_settings
from ..scheduler.builder import build_problem
from ..scheduler.problem import DAY_NAMES, Placement
from .routines import RoutineError, _new_routine, _summary, save_version
from .views import assignment_section_label, routine_detail, student_groups

VIEWS = ("batch", "master", "faculty", "room")
THEORY_BG, LAB_BG, BREAK_BG = "#DBEAFE", "#DCFCE7", "#E5E7EB"


# ============================================================================ view model
def _print_rows(rows):
    """Put simultaneous draft classes on separate rows to avoid overlapping merged cells."""
    for label, day, items in rows:
        lanes = [[]]
        for item in sorted(items, key=lambda c: c["start_slot"]):
            for lane in lanes:
                if not lane or lane[-1]["start_slot"] + lane[-1]["num_slots"] <= item["start_slot"]:
                    lane.append(item)
                    break
            else:
                lanes.append([item])
        for lane in lanes:
            yield label, day, lane


def _sections(detail: dict, view: str, ids: list[int] | None = None) -> list[dict]:
    """Split classes into printable sections: [{title, subtitle, rows:[(label, day, classes)]}]."""
    classes = detail["classes"]
    days = detail["grid"]["working_days"]
    slots = detail["grid"]["slots"]
    def fits_grid(c):
        first = c["start_slot"]
        last = first + c["num_slots"] - 1
        return (c["day"] in days and 0 <= first <= last < len(slots)
                and slots[first]["start"] == c["start_time"] and slots[last]["end"] == c["end_time"])

    if not slots or not all(map(fits_grid, classes)):
        raise RoutineError("This version no longer fits the academic calendar. Regenerate before exporting a grid.", 409)

    def by(key_id, key_label):
        groups = defaultdict(list)
        labels = {}
        for c in classes:
            groups[c[key_id]].append(c)
            labels[c[key_id]] = c[key_label]
        return groups, labels

    out = []
    groups_ = student_groups(detail)
    if view == "master":
        bcodes = sorted({c["batch_code"] for c in classes})
        rows = []
        for d in days:
            for grp in groups_:
                rows.append((f"{DAY_NAMES[d][:3]} · {grp['short']}", d, [c for c in grp["classes"] if c["day"] == d]))
        out.append({"title": "Master Routine – All Batches", "subtitle": f"Batches: {', '.join(bcodes)}", "rows": rows, "show": ("batch", "faculty", "room")})
        return out
    if view == "batch":
        for grp in groups_:
            if ids and grp["batch_id"] not in ids:
                continue
            rows = [(DAY_NAMES[d], d, [c for c in grp["classes"] if c["day"] == d]) for d in days]
            out.append({"title": grp["title"], "subtitle": grp["subtitle"], "rows": rows, "show": ("faculty", "room", "merged")})
        return out
    key = {"batch": ("batch_id", "batch_code"), "faculty": ("faculty_id", "faculty_name"), "room": ("room_id", "room_number")}[view]
    groups, labels = by(*key)
    for eid in sorted(groups, key=lambda i: str(labels[i])):
        if ids and eid not in ids:
            continue
        items = groups[eid]
        if view == "batch":
            c0 = items[0]
            title, sub = f"Batch {labels[eid]}", f"{c0['department']} · {c0['semester']}"
            show = ("faculty", "room")
        elif view == "faculty":
            title, sub = f"Faculty: {labels[eid]}", f"Weekly load: {sum(c['num_slots'] for c in items) * detail['grid']['slot_minutes'] / 60:g} h"
            show = ("batch", "room")
        else:
            c0 = items[0]
            title, sub = f"Room {labels[eid]} – {c0['room_name']}", c0["room_type"]
            show = ("batch", "faculty")
        rows = [(DAY_NAMES[d], d, [c for c in items if c["day"] == d]) for d in days]
        out.append({"title": title, "subtitle": sub, "rows": rows, "show": show})
    return out


def _cell_text(c: dict, show: tuple) -> list[str]:
    lines = [f"{c['course_code']} ({c['course_type']})", c["course_name"]]
    if "batch" in show:
        lines.append(f"Batch {c['batch_code']}" + (f" Sec {c['section_label']}" if c.get("section_label") else ""))
    if "merged" in show and c.get("is_merged"):
        lines.append(f"Merged: Sec {c['section_label']}" if c.get("section_label") else "All sections together")
    if "faculty" in show:
        lines.append(c["faculty_name"])
    if "room" in show:
        lines.append(f"Rm {c['room_number']} · {c['room_type']}")
    lines.append(f"{c['start_time']}–{c['end_time']}")
    return lines


def _header_lines(db: Session, detail: dict) -> list[str]:
    s = get_settings()
    depts = sorted({c["department"] for c in detail["classes"] if c["department"]})
    sems = sorted({c["semester"] for c in detail["classes"] if c["semester"]})
    dept_names = [d.name for d in db.scalars(select(m.Department).where(m.Department.code.in_(depts)))]
    v = detail["version"]
    status = "Validated – conflict-free" if v["is_valid"] else f"DRAFT – {v['conflict_count']} conflict(s)"
    return [
        s.university_name,
        f"Department: {', '.join(dept_names) or '-'}   |   Academic Session: {detail['routine']['academic_session']}   |   Semester: {', '.join(sems) or '-'}",
        f"{detail['routine']['name']} · Version {v['version_no']} · {status}"
        + ("  ·  PUBLISHED" if detail.get("is_published_version") else "")
        + f" · Printed {datetime.now():%d %b %Y %H:%M}",
    ]


# ============================================================================ PDF
LOGO = Path(__file__).resolve().parent.parent / "assets" / "stamford-logo.svg"


@lru_cache(maxsize=1)
def _logo_shapes() -> tuple[float, float, str, list[list[tuple[float, float]]]] | None:
    """Read the logo SVG (a background rect plus one M/L/Z path) into polygons."""
    if not LOGO.exists():
        return None
    src = LOGO.read_text(encoding="utf-8")
    w, h = (float(v) for v in re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', src).groups())
    bg = re.search(r'<rect[^>]*fill="(#[0-9a-fA-F]{6})"', src)
    d = re.search(r'<path[^>]* d="([^"]+)"', src).group(1)
    polys = []
    for sub in re.findall(r"M([^MZ]+)Z", d):
        nums = [float(n) for n in re.findall(r"-?[\d.]+", sub)]
        polys.append(list(zip(nums[0::2], nums[1::2])))
    return w, h, bg.group(1) if bg else "", polys


def _logo_drawing(height: float) -> Drawing | None:
    """The SVG logo as reportlab vector graphics (stays sharp at any zoom)."""
    shapes = _logo_shapes()
    if not shapes:
        return None
    w, h, bg, polys = shapes
    k = height / h
    dr = Drawing(w * k, height)
    if bg:
        dr.add(Rect(0, 0, w * k, height, rx=10 * k, ry=10 * k, fillColor=colors.HexColor(bg), strokeColor=None))
    p = GPath(fillColor=colors.white, strokeColor=None, fillMode=0)  # 0 = even-odd
    for poly in polys:
        (x, y), rest = poly[0], poly[1:]
        p.moveTo(x * k, height - y * k)
        for x, y in rest:
            p.lineTo(x * k, height - y * k)
        p.closePath()
    dr.add(p)
    return dr


def _pdf_title(text: str, style) -> list:
    """University logo (when present) beside the university name."""
    logo = _logo_drawing(11 * mm)
    if logo is None:
        return [Paragraph(escape(text), style)]
    t = Table([[logo, Paragraph(escape(text), style)]], colWidths=[logo.width + 3 * mm, None])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    return [t]


def export_pdf(db: Session, routine: m.GeneratedRoutine, version: m.RoutineVersion, view: str = "batch", ids: list[int] | None = None) -> bytes:
    if view not in VIEWS:
        raise RoutineError(f"view must be one of {VIEWS}")
    detail = routine_detail(db, routine, version)
    grid = detail["grid"]
    nslots = len(grid["slots"])
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=8 * mm, rightMargin=8 * mm, topMargin=8 * mm, bottomMargin=8 * mm, title=detail["routine"]["name"])
    h1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=14, leading=17, textColor=colors.HexColor("#1E3A8A"))
    h2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=11, leading=14)
    small = ParagraphStyle("small", fontName="Helvetica", fontSize=7.5, leading=9, textColor=colors.HexColor("#374151"))
    cell = ParagraphStyle("cell", fontName="Helvetica", fontSize=5.6, leading=6.6, alignment=1)
    cellb = ParagraphStyle("cellb", parent=cell, fontName="Helvetica-Bold")
    hdr = _header_lines(db, detail)
    story = []
    sections = _sections(detail, view, ids)
    if not sections:
        story += _pdf_title(hdr[0], h1)
        story.append(Paragraph("No classes match this selection.", small))
    page_w = landscape(A4)[0] - 16 * mm
    label_w = 26 * mm if view == "master" else 20 * mm
    col_w = (page_w - label_w) / nslots
    for i, sec in enumerate(sections):
        if i:
            story.append(PageBreak())
        story += [*_pdf_title(hdr[0], h1), Paragraph(escape(hdr[1]), small), Paragraph(escape(hdr[2]), small), Spacer(1, 3 * mm)]
        story += [Paragraph(escape(sec["title"]), h2), Paragraph(escape(sec["subtitle"]), small), Spacer(1, 2 * mm)]
        data = [["Day"] + [f"{s['start']}" for s in grid["slots"]]]
        style = [
            ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#9CA3AF")),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 6),
            ("FONT", (0, 1), (0, -1), "Helvetica-Bold", 6.5),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ]
        for r_i, (label, day, items) in enumerate(_print_rows(sec["rows"]), start=1):
            row = [label] + [""] * nslots
            brk = set(grid["breaks"].get(day, grid["breaks"].get(str(day), [])))
            for sidx in brk:
                style.append(("BACKGROUND", (sidx + 1, r_i), (sidx + 1, r_i), colors.HexColor(BREAK_BG)))
            # A forced draft placement can cover a break. Do not span the same cells twice.
            for item in items:
                brk.difference_update(range(item["start_slot"], item["start_slot"] + item["num_slots"]))
            for run_start, run_end in _runs(brk):
                lbl = grid["break_labels"].get(f"{day}:{run_start}", "Break")
                row[run_start + 1] = Paragraph(escape(lbl), cell)
                if run_end - run_start > 1:
                    style.append(("SPAN", (run_start + 1, r_i), (run_end, r_i)))
            for c in items:
                a, b = c["start_slot"] + 1, c["start_slot"] + c["num_slots"]
                lines = [escape(line) for line in _cell_text(c, sec["show"])]
                row[a] = Paragraph("<br/>".join([f"<b>{lines[0]}</b>"] + lines[1:]), cell)
                if b > a:
                    style.append(("SPAN", (a, r_i), (b, r_i)))
                bg = LAB_BG if c["course_type"] == "Lab" else THEORY_BG
                if c["conflicts"]:
                    bg = "#FEE2E2"
                style.append(("BACKGROUND", (a, r_i), (b, r_i), colors.HexColor(bg)))
            data.append(row)
        t = Table(data, colWidths=[label_w] + [col_w] * nslots, rowHeights=[12] + [54 if view != "master" else 46] * (len(data) - 1), repeatRows=1)
        t.setStyle(TableStyle(style))
        story.append(t)
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph(
            '<font backColor="#DBEAFE"> Theory </font>&nbsp; <font backColor="#DCFCE7"> Lab </font>&nbsp; <font backColor="#E5E7EB"> Break </font>&nbsp; blank = free period', small))
        _ = cellb
    doc.build(story)
    return buf.getvalue()


def _runs(slots) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for s in sorted(slots):
        if out and out[-1][1] == s:
            out[-1] = (out[-1][0], s + 1)
        else:
            out.append((s, s + 1))
    return out


# ============================================================================ Excel
MASTER_COLUMNS = ["Day", "Start", "End", "Batch", "Section", "Course Code", "Course Name", "Type", "Session", "Faculty Code", "Faculty", "Room", "Room Type"]


def export_xlsx(db: Session, routine: m.GeneratedRoutine, version: m.RoutineVersion) -> bytes:
    detail = routine_detail(db, routine, version)
    grid = detail["grid"]
    hdr = _header_lines(db, detail)
    wb = Workbook()
    ws = wb.active
    ws.title = "Master"
    thin = Side(style="thin", color="9CA3AF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_fill = PatternFill("solid", fgColor="1E3A8A")
    for i, line in enumerate(hdr, start=1):
        ws.cell(row=i, column=1, value=line).font = Font(bold=i == 1, size=13 if i == 1 else 10)
    hr = len(hdr) + 2
    for j, col in enumerate(MASTER_COLUMNS, start=1):
        c = ws.cell(row=hr, column=j, value=col)
        c.font, c.fill, c.border = Font(bold=True, color="FFFFFF"), head_fill, border
    for i, c in enumerate(detail["classes"], start=hr + 1):
        vals = [c["day_name"], c["start_time"], c["end_time"], c["batch_code"], c.get("section_label") or "", c["course_code"], c["course_name"], c["course_type"], c["session_index"] + 1, c["faculty_code"], c["faculty_name"], c["room_number"], c["room_type"]]
        fill = PatternFill("solid", fgColor=(LAB_BG if c["course_type"] == "Lab" else THEORY_BG)[1:])
        for j, v in enumerate(vals, start=1):
            cell = ws.cell(row=i, column=j, value=v)
            cell.border = border
            cell.fill = fill
    for j, w in enumerate([11, 7, 7, 8, 8, 11, 32, 8, 8, 12, 24, 8, 16], start=1):
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.freeze_panes = ws.cell(row=hr + 1, column=1)

    for view in ("batch", "faculty", "room"):
        for sec in _sections(detail, view):
            name = (sec["title"].replace("Faculty: ", "F-").replace("Batch ", "B-").replace("Room ", "R-"))[:31]
            for ch in "[]:*?/\\":
                name = name.replace(ch, "-")
            if name in wb.sheetnames:
                name = name[:28] + str(len(wb.sheetnames))
            sh = wb.create_sheet(name)
            _grid_sheet(sh, hdr, sec, grid, border, head_fill)
    buf = io.BytesIO()
    # All exported text is literal, including course codes that start with "=".
    for sheet in wb:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
    wb.save(buf)
    return buf.getvalue()


def _grid_sheet(sh, hdr, sec, grid, border, head_fill) -> None:
    sh.cell(row=1, column=1, value=hdr[0]).font = Font(bold=True, size=12)
    sh.cell(row=2, column=1, value=hdr[1])
    sh.cell(row=3, column=1, value=f"{sec['title']} — {sec['subtitle']}").font = Font(bold=True)
    r0 = 5
    sh.cell(row=r0, column=1, value="Day").font = Font(bold=True, color="FFFFFF")
    sh.cell(row=r0, column=1).fill = head_fill
    for j, s in enumerate(grid["slots"], start=2):
        c = sh.cell(row=r0, column=j, value=f"{s['start']}-{s['end']}")
        c.font, c.fill, c.alignment = Font(bold=True, color="FFFFFF", size=8), head_fill, Alignment(text_rotation=90)
        sh.column_dimensions[get_column_letter(j)].width = 9
    sh.column_dimensions["A"].width = 14
    wrap = Alignment(wrap_text=True, vertical="center", horizontal="center")
    for i, (label, day, items) in enumerate(_print_rows(sec["rows"]), start=r0 + 1):
        sh.row_dimensions[i].height = 78
        sh.cell(row=i, column=1, value=label).font = Font(bold=True)
        brk = grid["breaks"].get(day, grid["breaks"].get(str(day), []))
        for sidx in brk:
            c = sh.cell(row=i, column=sidx + 2, value="Break")
            c.fill = PatternFill("solid", fgColor=BREAK_BG[1:])
            c.alignment = wrap
        for cl in items:
            a, b = cl["start_slot"] + 2, cl["start_slot"] + cl["num_slots"] + 1
            c = sh.cell(row=i, column=a, value="\n".join(_cell_text(cl, sec["show"])))
            c.alignment = wrap
            c.font = Font(size=8)
            c.fill = PatternFill("solid", fgColor=(LAB_BG if cl["course_type"] == "Lab" else THEORY_BG)[1:])
            if b > a:
                sh.merge_cells(start_row=i, start_column=a, end_row=i, end_column=b)
        for j in range(1, len(grid["slots"]) + 2):
            sh.cell(row=i, column=j).border = border


# ============================================================================ JSON bundle
def export_bundle(db: Session, routine: m.GeneratedRoutine, version: m.RoutineVersion) -> dict:
    detail = routine_detail(db, routine, version)
    return {
        "format": "routine-bundle/v1",
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "academic_session": detail["routine"]["academic_session"],
        "routine": {"name": routine.name, "strategy": routine.strategy, "version_no": version.version_no, "is_valid": version.is_valid},
        "batches": detail["routine"]["batch_codes"],
        "classes": [
            {
                "batch": c["batch_code"],
                "section": c.get("section_label") or "",
                "course": c["course_code"],
                "session": c["session_index"],
                "faculty": c["faculty_code"],
                "room": c["room_number"],
                "day": c["day_name"],
                "start": c["start_time"],
                "end": c["end_time"],
            }
            for c in detail["classes"]
        ],
    }


def import_bundle(db: Session, bundle: dict, *, user_id: int | None, name: str | None = None) -> dict:
    if not isinstance(bundle, dict) or bundle.get("format") != "routine-bundle/v1":
        raise RoutineError("Unsupported file: expected format 'routine-bundle/v1'.")
    from ..scheduler.builder import current_session

    rows = bundle.get("classes")
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise RoutineError("The file has no classes to import.")
    if not isinstance(bundle.get("routine", {}), dict) or not isinstance(bundle.get("batches", []), list):
        raise RoutineError("The file is damaged: unexpected structure.")
    if any(not isinstance(code, str) for code in bundle.get("batches", [])) or any(
        not isinstance(row.get("batch", ""), str) for row in rows
    ):
        raise RoutineError("Batch codes must be strings.", 422)
    sess = current_session(db)
    batches = {b.code: b for b in db.scalars(select(m.Batch))}
    rooms = {r.number: r for r in db.scalars(select(m.Room))}
    faculty = {f.code: f for f in db.scalars(select(m.Faculty))}
    cas: dict[tuple, m.CourseAssignment] = {}
    by_course: dict[tuple, list] = defaultdict(list)
    for ca in db.scalars(select(m.CourseAssignment)):
        cas[(ca.batch.code, ca.course.code, assignment_section_label(ca))] = ca
        by_course[(ca.batch.code, ca.course.code)].append(ca)
    day_idx = {n.lower(): i for i, n in enumerate(DAY_NAMES)} | {n[:3].lower(): i for i, n in enumerate(DAY_NAMES)}
    batch_ids = sorted({batches[c].id for c in bundle.get("batches", []) if c in batches} | {batches[r["batch"]].id for r in bundle["classes"] if r.get("batch") in batches})
    problem = build_problem(db, sess, batch_ids)
    g = problem.grid
    errors, placements, overrides = [], [], {}
    for i, row in enumerate(bundle.get("classes", []), start=1):
        bc, cc = str(row.get("batch")), str(row.get("course"))
        ca = cas.get((bc, cc, str(row.get("section") or "")))
        if ca is None and not row.get("section") and len(by_course.get((bc, cc), [])) == 1:
            ca = by_course[(bc, cc)][0]  # older files without a section column
        room = rooms.get(str(row.get("room")))
        day = day_idx.get(str(row.get("day", "")).lower())
        if ca is None:
            errors.append(f"Row {i}: unknown batch/course {row.get('batch')}/{row.get('course')}")
            continue
        if room is None:
            errors.append(f"Row {i}: unknown room {row.get('room')}")
            continue
        if day is None:
            errors.append(f"Row {i}: unknown day {row.get('day')}")
            continue
        try:
            start = g.slot_of(row["start"])
            end = g.slot_of(row["end"], ceil=True)
            if row["start"].strip().zfill(5) != g.slot_start_time(start) or row["end"].strip().zfill(5) != g.slot_end_time(end - 1):
                raise ValueError
            key = (ca.id, int(str(row.get("session", 0))))
            if key not in problem._by_key or end <= start:
                raise ValueError
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            errors.append(f"Row {i}: bad start, end or session")
            continue
        fac = faculty.get(str(row.get("faculty")))
        if row.get("faculty") and fac is None:
            errors.append(f"Row {i}: unknown faculty {row['faculty']}")
            continue
        if fac and fac.id != ca.faculty_id:
            overrides[key] = fac.id
        placements.append(Placement(ca.id, key[1], day, start, end - start, room.id))
    if not placements:
        raise RoutineError("Import failed: " + "; ".join(errors[:5]))
    if overrides:
        problem = build_problem(db, sess, batch_ids, faculty_overrides=overrides)
    routine = _new_routine(db, sess, "import", bundle.get("routine", {}).get("strategy", "balanced") if bundle.get("routine", {}).get("strategy") in ("balanced", "min_gaps", "max_room_util", "faculty_pref") else "balanced", batch_ids, user_id, "Imported")
    routine.name = (name or f"Imported – {bundle.get('routine', {}).get('name', 'routine')}")[:120]
    v = save_version(db, routine, problem, placements, note=f"Imported {len(placements)} classes" + (f"; {len(errors)} row(s) skipped" if errors else ""), user_id=user_id, faculty_overrides=overrides)
    db.commit()
    return {"routine": _summary(routine, v), "imported": len(placements), "errors": errors}


def xlsx_to_bundle(data: bytes) -> dict:
    try:
        return _read_xlsx(data)
    except RoutineError:
        raise
    except Exception:  # noqa: BLE001 — any damaged or foreign workbook
        raise RoutineError("This is not a readable routine .xlsx export.", 422)


def _read_xlsx(data: bytes) -> dict:
    wb = load_workbook(io.BytesIO(data), read_only=True)
    if "Master" not in wb.sheetnames:
        raise RoutineError("Workbook has no 'Master' sheet.")
    ws = wb["Master"]
    rows = list(ws.iter_rows(values_only=True))
    hdr_idx = next((i for i, r in enumerate(rows) if r and r[0] == "Day" and "Course Code" in r), None)
    if hdr_idx is None:
        raise RoutineError("Master sheet header row not found.")
    cols = {name: j for j, name in enumerate(rows[hdr_idx])}
    classes = []
    for r in rows[hdr_idx + 1 :]:
        if not r or r[0] is None:
            continue
        classes.append(
            {
                "batch": str(r[cols["Batch"]]),
                "section": str(r[cols["Section"]] or "") if "Section" in cols else "",
                "course": str(r[cols["Course Code"]]),
                "session": int(r[cols["Session"]]) - 1,
                "faculty": str(r[cols["Faculty Code"]]),
                "room": str(r[cols["Room"]]),
                "day": str(r[cols["Day"]]),
                "start": str(r[cols["Start"]]),
                "end": str(r[cols["End"]]),
            }
        )
    return {"format": "routine-bundle/v1", "routine": {"name": "Excel import"}, "batches": sorted({c["batch"] for c in classes}), "classes": classes}
