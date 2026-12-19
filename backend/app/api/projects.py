"""API: tài khoản, đề tài và kế hoạch (nguồn ES)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..components import pipeline
from ..components.plan_report_processor import plan as plan_c
from ..db import get_db
from .common import current_user, get_project, project_tx, to_dict

router = APIRouter(prefix="/api")


@router.get("/users")
def users(db: Session = Depends(get_db)):
    return [to_dict(u) for u in db.scalars(select(m.User).order_by(m.User.id))]


@router.get("/me")
def me(user: m.User = Depends(current_user)):
    return to_dict(user)


# ------------------------------------------------------------------ đề tài
def _summary(db: Session, p: m.Project) -> dict:
    d = to_dict(p)
    d["owner"] = to_dict(db.get(m.User, p.owner_id))
    d["members"] = [{"user": to_dict(db.get(m.User, pm.user_id)), "role": pm.role}
                    for pm in db.scalars(select(m.ProjectMember).where(m.ProjectMember.project_id == p.id))]
    f = list(db.scalars(select(m.SignalRecord).where(m.SignalRecord.project_id == p.id, m.SignalRecord.resolved_at.is_(None))))
    d["signals"] = {s: sum(1 for x in f if x.severity == s) for s in ("high", "warning", "info")}
    d["signals_pending"] = sum(1 for x in f if x.review_state == "PENDING" and x.severity != "info")
    d["proposed_links"] = db.scalar(select(func.count(m.TraceLink.id)).where(
        m.TraceLink.project_id == p.id, m.TraceLink.status == "PROPOSED", m.TraceLink.closed_at.is_(None))) or 0
    d["discrepancies"] = db.scalar(select(func.count(m.Discrepancy.id)).where(
        m.Discrepancy.project_id == p.id, m.Discrepancy.valid_to.is_(None),
        m.Discrepancy.result.in_(("BEHIND", "AHEAD")))) or 0
    os_p = db.scalar(select(m.State).where(m.State.project_id == p.id, m.State.object_type == "project",
                                           m.State.perspective == "OS", m.State.valid_to.is_(None)))
    d["os"] = {"progress": os_p.progress, "verification": os_p.verification} if os_p else None
    return d


@router.get("/projects")
def projects(user: m.User = Depends(current_user), db: Session = Depends(get_db)):
    q = (select(m.Project).join(m.ProjectMember, m.ProjectMember.project_id == m.Project.id)
         .where(m.ProjectMember.user_id == user.id).order_by(m.Project.id))
    return [_summary(db, p) for p in db.scalars(q)]


@router.get("/projects/{pid}")
def project(pid: int, db: Session = Depends(get_db), user: m.User = Depends(current_user)):
    p = get_project(db, pid)
    d = _summary(db, p)
    d["my_role"] = (db.get(m.ProjectMember, (pid, user.id)) or m.ProjectMember(role=None)).role
    d["sources"] = [to_dict(c, exclude=("config",)) | {"repo": c.config.get("repo")} for c in
                    db.scalars(select(m.SourceConnection).where(m.SourceConnection.project_id == pid))]
    d["counts"] = {
        "artifacts": db.scalar(select(func.count(m.Artifact.id)).where(m.Artifact.project_id == pid)) or 0,
        "versions": db.scalar(select(func.count(m.ArtifactVersion.id)).where(m.ArtifactVersion.project_id == pid)) or 0,
        "reports": db.scalar(select(func.count(m.Report.id)).where(m.Report.project_id == pid)) or 0,
        "links": db.scalar(select(func.count(m.TraceLink.id)).where(m.TraceLink.project_id == pid,
                                                                     m.TraceLink.closed_at.is_(None))) or 0,
        "events": db.scalar(select(func.count(m.Event.id)).where(m.Event.project_id == pid)) or 0,
    }
    return d


@router.post("/projects/{pid}/recompute")
def recompute(pid: int, db: Session = Depends(get_db), user: m.User = Depends(current_user)):
    get_project(db, pid)
    with project_tx(db, pid):
        res = pipeline.tick(db, pid)
    return res


# ------------------------------------------------------------------ kế hoạch (nguồn ES, chỉ xem)
@router.get("/projects/{pid}/plan")
def plan(pid: int, db: Session = Depends(get_db)):
    get_project(db, pid)
    names = {u.id: u.full_name for u in db.scalars(select(m.User))}
    versions = [{"id": v.id, "version_no": v.version_no, "status": v.status, "note": v.note,
                 "effective_from": v.effective_from.isoformat(), "created_by_name": names.get(v.created_by),
                 "reviewed_by_name": names.get(v.reviewed_by), "reviewed_at": v.reviewed_at.isoformat() if v.reviewed_at else None}
                for v in db.scalars(select(m.PlanVersion).where(m.PlanVersion.project_id == pid).order_by(m.PlanVersion.version_no))]
    return {"spec": plan_c.plan_spec(db, pid), "plan": plan_c.plan_to_json(db, pid), "versions": versions,
            "items": plan_c.plan_items(db, pid)}


@router.get("/projects/{pid}/plan-items")
def plan_items(pid: int, db: Session = Depends(get_db)):
    """Mục kế hoạch để gắn nhận định khi SV tự nhập, không qua bước tách tự động."""
    get_project(db, pid)
    return plan_c.plan_items(db, pid)
