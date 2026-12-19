"""C2 – tiếp nhận kế hoạch.

Nhập theo mã, kiểm tra ràng buộc (SC2, SC3, Intake Bảng 2.2), lưu thành phiên bản (PlanVersion) -> nguồn của ES.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ... import models as m
from ...core import iso, now
from ..provenance import Run, agent_for_user, relate
from .aliases import sync_plan_aliases


class PlanError(ValueError):
    def __init__(self, errors: list[str], warnings: list[str]):
        super().__init__("; ".join(errors))
        self.errors, self.warnings = errors, warnings


def _d(v) -> datetime | None:
    if v in (None, ""):
        return None
    return v if isinstance(v, datetime) else datetime.fromisoformat(v)


def plan_to_json(db: Session, project_id: int) -> dict:
    p = db.get(m.Project, project_id)
    goals = list(db.scalars(select(m.Goal).where(m.Goal.project_id == project_id).order_by(m.Goal.code)))
    ms = list(db.scalars(select(m.Milestone).where(m.Milestone.project_id == project_id).order_by(m.Milestone.due_date)))
    tasks = list(db.scalars(select(m.Task).where(m.Task.project_id == project_id).order_by(m.Task.id)))
    crits = list(db.scalars(select(m.Criterion).where(m.Criterion.project_id == project_id).order_by(m.Criterion.id)))
    return {
        "project": {"id": p.id, "title": p.title, "start": iso(p.start_date), "end": iso(p.end_date)},
        "goals": [{"id": g.id, "code": g.code, "description": g.description, "priority": g.priority} for g in goals],
        "milestones": [{"id": x.id, "code": x.code, "name": x.name, "due": iso(x.due_date), "start": iso(x.start_date),
                        "goal_ids": x.goal_ids} for x in ms],
        "tasks": [{"id": t.id, "code": t.code, "title": t.title, "description": t.description,
                   "milestone_id": t.milestone_id, "assignee_id": t.assignee_id, "due": iso(t.due_date),
                   "start": iso(t.start_date), "output_paths": t.output_paths, "depends_on": t.depends_on} for t in tasks],
        "criteria": [{"id": c.id, "code": c.code, "description": c.description, "verification_method": c.verification_method,
                      "task_id": c.task_id, "milestone_id": c.milestone_id, "goal_id": c.goal_id, "check": c.check} for c in crits],
    }


def validate_plan(spec: dict) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    codes = [g["code"] for g in spec.get("goals", [])] + [x["code"] for x in spec.get("milestones", [])] + \
            [t["code"] for t in spec.get("tasks", [])] + [c["code"] for t in spec.get("tasks", []) for c in t.get("criteria", [])] + \
            [c["code"] for x in spec.get("milestones", []) for c in x.get("criteria", [])] + \
            [c["code"] for g in spec.get("goals", []) for c in g.get("criteria", [])]
    dup = {c for c in codes if codes.count(c) > 1}
    if dup:
        errors.append(f"Mã bị trùng: {', '.join(sorted(dup))}")
    goal_codes = {g["code"] for g in spec.get("goals", [])}
    if not goal_codes:
        errors.append("Đề tài phải có ít nhất một Goal (R2).")
    ms_by = {x["code"]: x for x in spec.get("milestones", [])}
    for x in spec.get("milestones", []):
        if not x.get("due"):
            errors.append(f"{x['code']}: Milestone phải có hạn.")
        if not x.get("goals"):
            errors.append(f"{x['code']}: Milestone phải hướng tới ít nhất một Goal (R5).")
        for g in x.get("goals", []):
            if g not in goal_codes:
                errors.append(f"{x['code']}: Goal {g} không tồn tại.")
    task_codes = {t["code"] for t in spec.get("tasks", [])}
    for t in spec.get("tasks", []):
        msc = t.get("milestone")
        if msc and msc not in ms_by:
            errors.append(f"{t['code']}: Milestone {msc} không tồn tại.")
        elif msc and t.get("due") and ms_by[msc].get("due") and _d(t["due"]) > _d(ms_by[msc]["due"]):
            errors.append(f"{t['code']}: hạn của Task muộn hơn hạn của {msc} (SC3).")
        if not t.get("criteria"):
            warnings.append(f"{t['code']}: chưa có tiêu chí nghiệm thu; OS sẽ chỉ dựa trên nhận định gắn trực tiếp.")
        for dc in t.get("depends_on", []):
            if dc not in task_codes:
                warnings.append(f"{t['code']}: phụ thuộc {dc} không tồn tại.")
    used_goals = {g for x in spec.get("milestones", []) for g in x.get("goals", [])}
    for g in goal_codes - used_goals:
        warnings.append(f"{g}: chưa có Milestone nào hướng tới.")
    return errors, warnings


def save_plan(db: Session, project_id: int, spec: dict, user_id: int | None, note: str = "",
              effective_from: datetime | None = None, approved_by: int | None = None) -> m.PlanVersion:
    """Áp spec thành kế hoạch hiện hành (APPROVED) và lưu thành một phiên bản mới.

    spec = {goals:[{code,description,priority}], milestones:[{code,name,due,start?,goals:[..],criteria:[..]}],
               tasks:[{code,title,description,milestone,assignee,due,start,output_paths,depends_on,criteria:[{code,description,verification_method,check}]}]}"""
    errors, warnings = validate_plan(spec)
    if errors:
        raise PlanError(errors, warnings)
    run = Run(db, project_id, "C2", "plan_intake", user_id=user_id, plan="plan-validate-v1")
    cur_g = {g.code: g for g in db.scalars(select(m.Goal).where(m.Goal.project_id == project_id))}
    cur_m = {x.code: x for x in db.scalars(select(m.Milestone).where(m.Milestone.project_id == project_id))}
    cur_t = {t.code: t for t in db.scalars(select(m.Task).where(m.Task.project_id == project_id))}
    cur_c = {c.code: c for c in db.scalars(select(m.Criterion).where(m.Criterion.project_id == project_id))}
    users = {u.email: u.id for u in db.scalars(select(m.User))}

    def upsert(cur, model, code, **vals):
        obj = cur.pop(code, None)
        if obj is None:
            obj = model(project_id=project_id, code=code, **vals)
            db.add(obj)
        else:
            for k, v in vals.items():
                setattr(obj, k, v)
        db.flush()
        return obj

    gid = {}
    for g in spec.get("goals", []):
        gid[g["code"]] = upsert(cur_g, m.Goal, g["code"], description=g["description"], priority=g.get("priority", 1)).id
        for c in g.get("criteria", []):  # tiêu chí cấp mục tiêu: định nghĩa "đạt mục tiêu" (GA1)
            upsert(cur_c, m.Criterion, c["code"], description=c["description"],
                   verification_method=c.get("verification_method", ""), task_id=None, milestone_id=None,
                   goal_id=gid[g["code"]], check=c.get("check"))
    mid = {}
    for x in spec.get("milestones", []):
        o = upsert(cur_m, m.Milestone, x["code"], name=x["name"], due_date=_d(x["due"]), start_date=_d(x.get("start")),
                   goal_ids=[gid[g] for g in x.get("goals", [])])
        mid[x["code"]] = o.id
        for c in x.get("criteria", []):
            upsert(cur_c, m.Criterion, c["code"], description=c["description"],
                   verification_method=c.get("verification_method", ""), task_id=None, milestone_id=o.id, goal_id=None,
                   check=c.get("check"))
    for t in spec.get("tasks", []):
        a = t.get("assignee")
        o = upsert(cur_t, m.Task, t["code"], title=t["title"], description=t.get("description", ""),
                   milestone_id=mid.get(t.get("milestone")), assignee_id=users.get(a, a if isinstance(a, int) else None),
                   due_date=_d(t.get("due")), start_date=_d(t.get("start")), output_paths=t.get("output_paths", []),
                   depends_on=t.get("depends_on", []))
        for c in t.get("criteria", []):
            upsert(cur_c, m.Criterion, c["code"], description=c["description"],
                   verification_method=c.get("verification_method", ""), task_id=o.id, milestone_id=None, goal_id=None,
                   check=c.get("check"))
    for coll in (cur_c, cur_t, cur_m, cur_g):  # đối tượng bị bỏ khỏi kế hoạch (lịch sử vẫn ở PlanVersion cũ)
        for obj in coll.values():
            db.delete(obj)
    db.flush()
    last = _last_approved(db, project_id)
    if last:
        last.status = "SUPERSEDED"
    pv = m.PlanVersion(project_id=project_id, version_no=_next_no(db, project_id), created_by=user_id, note=note)
    db.add(pv)
    pv.plan, pv.status, pv.effective_from = plan_to_json(db, project_id), "APPROVED", effective_from or now()
    pv.reviewed_by = approved_by
    pv.reviewed_at = now() if approved_by else None
    db.flush()
    run.generated("plan_version", pv.id, bundle="declared")
    if last:
        relate(db, project_id, "wasRevisionOf", "plan_version", pv.id, "plan_version", last.id)
    if approved_by and approved_by != user_id:
        relate(db, project_id, "wasAttributedTo", "plan_version", pv.id, "agent", agent_for_user(db, approved_by).id,
               bundle="reviewed")
    sync_plan_aliases(db, project_id)
    run.finish("PlanChanged", {"plan_version": pv.version_no, "warnings": warnings, "created_by": pv.created_by,
                               "by": approved_by or user_id})
    pv.warnings = warnings  # type: ignore[attr-defined]
    return pv


def _last_approved(db: Session, project_id: int) -> m.PlanVersion | None:
    return db.scalar(select(m.PlanVersion).where(m.PlanVersion.project_id == project_id, m.PlanVersion.status == "APPROVED")
                     .order_by(m.PlanVersion.version_no.desc()).limit(1))


def _next_no(db: Session, project_id: int) -> int:
    return (db.scalar(select(func.max(m.PlanVersion.version_no)).where(m.PlanVersion.project_id == project_id)) or 0) + 1


def plan_spec(db: Session, project_id: int) -> dict:
    """Kế hoạch hiện hành ở dạng spec (để chỉnh sửa trên giao diện)."""
    pj = plan_to_json(db, project_id)
    g_code = {g["id"]: g["code"] for g in pj["goals"]}
    m_code = {x["id"]: x["code"] for x in pj["milestones"]}
    emails = {u.id: u.email for u in db.scalars(select(m.User))}
    crit = lambda pred: [{"code": c["code"], "description": c["description"], "verification_method": c["verification_method"],
                          "check": c["check"]} for c in pj["criteria"] if pred(c)]
    return {
        "goals": [{"code": g["code"], "description": g["description"], "priority": g["priority"],
                   "criteria": crit(lambda c, g=g: c.get("goal_id") == g["id"])} for g in pj["goals"]],
        "milestones": [{"code": x["code"], "name": x["name"], "due": x["due"], "start": x["start"],
                        "goals": [g_code[i] for i in x["goal_ids"] if i in g_code],
                        "criteria": crit(lambda c, x=x: c["milestone_id"] == x["id"])} for x in pj["milestones"]],
        "tasks": [{"code": t["code"], "title": t["title"], "description": t["description"],
                   "milestone": m_code.get(t["milestone_id"]), "assignee": emails.get(t["assignee_id"]),
                   "due": t["due"], "start": t["start"], "output_paths": t["output_paths"], "depends_on": t["depends_on"],
                   "criteria": crit(lambda c, t=t: c["task_id"] == t["id"])} for t in pj["tasks"]],
    }


def plan_items(db: Session, project_id: int) -> list[dict]:
    pj = plan_to_json(db, project_id)
    t_code = {t["id"]: t["code"] for t in pj["tasks"]}
    m_code = {x["id"]: x["code"] for x in pj["milestones"]}
    g_code = {g["id"]: g["code"] for g in pj["goals"]}
    items = [{"code": x["code"], "type": "milestone", "text": x["name"], "parent": None} for x in pj["milestones"]]
    items += [{"code": t["code"], "type": "task", "text": f"{t['title']} {t['description']}", "parent": m_code.get(t["milestone_id"])}
              for t in pj["tasks"]]
    items += [{"code": c["code"], "type": "criterion", "text": c["description"],
               "parent": t_code.get(c["task_id"]) or m_code.get(c["milestone_id"]) or g_code.get(c.get("goal_id"))}
              for c in pj["criteria"]]
    # bí danh đã xác nhận từ nguồn khác (đề cương, issue, người dùng) giúp nhận ra đối tượng khi nhận định không ghi mã
    code_of = {(t, o["id"]): o["code"] for t, key in (("milestone", "milestones"), ("task", "tasks"), ("criterion", "criteria"))
               for o in pj[key]}
    extra: dict[str, list[str]] = {}
    for a in db.scalars(select(m.EntityAlias).where(m.EntityAlias.project_id == project_id, m.EntityAlias.status == "CONFIRMED",
                                                    m.EntityAlias.source != "plan")):
        c = code_of.get((a.object_type, a.object_id))
        if c:
            extra.setdefault(c, []).append(a.alias)
    for it in items:
        if it["code"] in extra:
            it["aliases"] = extra[it["code"]]
            it["text"] += " " + " ".join(extra[it["code"]])
    return items
