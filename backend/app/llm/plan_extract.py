"""Hoàn thiện bản nháp kế hoạch mà LLM trích từ đề cương (LLR-01.1, 02.1–02.3).

LLM trả các mục tiêu, giai đoạn, công việc và tiêu chí kèm đoạn trích nguồn, nối với nhau bằng chỉ số. `assemble` gán
mã, quy hạn về cuối ngày, khớp người phụ trách với thành viên và tìm vị trí đoạn nguồn trong văn bản. Phần đề cương
không nêu (hạn của giai đoạn, mục tiêu mà giai đoạn hướng tới) được điền tạm và luôn kèm cảnh báo. Không có gì ở đây
được lưu thành kế hoạch nếu người dùng chưa xác nhận.

Hạn: ngày dd/mm/yyyy, yyyy-mm-dd, dd/mm (lấy năm của ngày bắt đầu), hoặc “tuần a–b” tính từ ngày bắt đầu.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from ..core import phrase_overlap, strip_accents


def _n(s: str) -> str:
    """Chữ thường, bỏ dấu."""
    return strip_accents((s or "").lower()).strip()


_DATE = [
    (re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"), "ymd"),
    (re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b"), "dmy"),
    (re.compile(r"\b(\d{1,2})/(\d{1,2})\b(?!/)"), "dm"),
]
_WEEKS = re.compile(r"\btuan\s*(\d+)\s*(?:[-–—]|den)\s*(\d+)\b|\btuan\s*(\d+)\b")
_PATH = re.compile(r"`([\w./*-]+\.[\w*]+|[\w-]+/[\w./*-]*)`")


@dataclass
class _Draft:
    goals: list = field(default_factory=list)
    milestones: list = field(default_factory=list)
    tasks: list = field(default_factory=list)
    spans: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)


LOCAL_TZ = timezone(timedelta(hours=7))  # giờ Việt Nam; hạn ghi trong đề cương là cuối ngày theo giờ địa phương


def _eod(y: int, mo: int, d: int) -> datetime:
    return datetime(y, mo, d, 23, 59, tzinfo=LOCAL_TZ).astimezone(timezone.utc)


def _eod_of(dt: datetime) -> datetime:
    loc = dt.astimezone(LOCAL_TZ)
    return _eod(loc.year, loc.month, loc.day)


def _date(s: str, start: datetime | None) -> datetime | None:
    for rx, kind in _DATE:
        m = rx.search(s)
        if not m:
            continue
        try:
            if kind == "ymd":
                y, mo, d = map(int, m.groups())
            elif kind == "dmy":
                d, mo, y = map(int, m.groups())
            else:
                if not start:
                    continue
                d, mo = map(int, m.groups())
                y = start.year + (1 if start and mo < start.month - 1 else 0)
            return _eod(y, mo, d)
        except ValueError:
            continue
    w = _WEEKS.search(_n(s))
    if w and start:
        end_week = int(w.group(2) or w.group(3))
        return _eod_of(start + timedelta(weeks=end_week))
    return None


def _assignee(text: str, members: list[dict]) -> str | None:
    norm = _n(text)
    best = None
    for mbr in members:
        full = _n(mbr.get("name") or "")
        given = full.split()[-1] if full else ""
        login = (mbr.get("login") or "").lower()
        if full and full in norm:
            return mbr.get("email")
        if given and re.search(rf"(phu trach|thuc hien|\(|\[|,|:|–|-)\s*[^)\]]*\b{re.escape(given)}\b", norm):
            best = best or mbr.get("email")
        elif login and login in norm:
            best = best or mbr.get("email")
    return best


def _finish(d: _Draft, start: datetime | None, end: datetime | None) -> None:
    # Hạn của mốc: nếu thiếu thì lấy hạn muộn nhất của công việc, rồi chia đều trong khoảng đề tài.
    for ms in d.milestones:
        if not ms["due"]:
            dues = [t["due"] for t in d.tasks if t["milestone"] == ms["code"] and t["due"]]
            if dues:
                ms["due"] = max(dues)
    missing = [ms for ms in d.milestones if not ms["due"]]
    if missing and start and end:
        n = len(d.milestones)
        for k, ms in enumerate(d.milestones):
            if not ms["due"]:
                due = _eod_of(start + (end - start) * (k + 1) / n)
                ms["due"] = min(due, end).isoformat()
                d.warnings.append(f"{ms['code']}: đề cương không nêu hạn; đã chia đều theo thời gian đề tài, cần kiểm tra.")
    elif missing:
        for ms in missing:
            d.warnings.append(f"{ms['code']}: đề cương không nêu hạn; cần nhập hạn.")

    # Công việc có hạn muộn hơn mốc: bỏ hạn riêng, dùng hạn của mốc.
    by = {ms["code"]: ms for ms in d.milestones}
    for t in d.tasks:
        ms = by.get(t["milestone"])
        if t["due"] and ms and ms["due"] and t["due"] > ms["due"]:
            d.warnings.append(f"{t['code']}: hạn muộn hơn hạn {ms['code']}; đã dùng hạn của mốc.")
            t["due"] = None

    # Mốc mà LLM không gắn mục tiêu: tạm gán mục tiêu trùng nhiều từ nhất với tên mốc và công việc của mốc.
    for ms in d.milestones:
        if not d.goals:
            break
        if ms["goals"]:
            continue
        if len(d.goals) == 1:
            ms["goals"] = [d.goals[0]["code"]]
            continue
        ctx = ms["name"] + " " + " ".join(t["title"] for t in d.tasks if t["milestone"] == ms["code"])
        scored = sorted(((phrase_overlap(g["description"], ctx), -k, g["code"]) for k, g in enumerate(d.goals)), reverse=True)
        ms["goals"] = [scored[0][2]]
        if scored[0][0] == 0:
            d.warnings.append(f"{ms['code']}: không rõ hướng tới mục tiêu nào; tạm gán {scored[0][2]}.")
    if not d.goals:
        d.warnings.append("Không tìm thấy mục tiêu nào trong đề cương; cần thêm ít nhất một mục tiêu.")

    for t in d.tasks:
        if not t["criteria"]:
            d.warnings.append(f"{t['code']}: chưa có tiêu chí nghiệm thu.")


def assemble(raw: dict, text: str, start: datetime | None = None, end: datetime | None = None,
             members: list[dict] | None = None) -> dict:
    """Ghép kết quả có cấu trúc của LLM (chỉ số thay cho mã) thành spec, gán mã và tìm vị trí đoạn nguồn."""
    members = members or []
    d = _Draft()

    def span(code: str, quote: str | None) -> None:
        q = (quote or "").strip()
        k = text.find(q) if q else -1
        if k >= 0:
            d.spans[code] = {"start": k, "end": k + len(q), "text": q}

    def iso(s: str | None) -> str | None:
        if not s:
            return None
        dt = _date(s, start)
        return dt.isoformat() if dt else None

    for g in raw.get("goals", []):
        code = f"G{len(d.goals) + 1}"
        d.goals.append({"code": code, "description": g["description"].strip(), "priority": len(d.goals) + 1})
        span(code, g.get("source_quote"))
    for x in raw.get("milestones", []):
        code = f"M{len(d.milestones) + 1}"
        goals = [d.goals[i]["code"] for i in x.get("goal_indexes", []) if 0 <= i < len(d.goals)]
        d.milestones.append({"code": code, "name": x["name"].strip(), "due": iso(x.get("due")), "goals": goals, "criteria": []})
        span(code, x.get("source_quote"))
    crit_no = 0
    for t in raw.get("tasks", []):
        code = f"T{len(d.tasks) + 1}"
        mi = t.get("milestone_index")
        if mi is None or not (0 <= mi < len(d.milestones)):
            if not d.milestones:
                d.milestones.append({"code": "M1", "name": "Giai đoạn thực hiện", "due": None, "goals": [], "criteria": []})
            mi = len(d.milestones) - 1
        crits = []
        for c in t.get("criteria", []):
            crit_no += 1
            crits.append({"code": f"AC{crit_no}", "description": c["description"].strip(), "verification_method": None, "check": None})
            span(f"AC{crit_no}", c.get("source_quote"))
        d.tasks.append({"code": code, "title": t["title"].strip()[:160], "description": "", "milestone": d.milestones[mi]["code"],
                        "assignee": _assignee(f"phụ trách: {t['assignee_name']}", members) if t.get("assignee_name") else None,
                        "due": iso(t.get("due")), "output_paths": sorted(set(_PATH.findall(t.get("source_quote") or ""))),
                        "depends_on": [], "criteria": crits, "_deps": t.get("depends_on_indexes", [])})
        span(code, t.get("source_quote"))
    for t in d.tasks:
        t["depends_on"] = [d.tasks[i]["code"] for i in t.pop("_deps") if 0 <= i < len(d.tasks) and d.tasks[i] is not t]
    _finish(d, start, end)
    return {"spec": {"goals": d.goals, "milestones": d.milestones, "tasks": d.tasks}, "spans": d.spans, "warnings": d.warnings}
