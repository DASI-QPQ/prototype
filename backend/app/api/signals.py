"""API: phát hiện, quyết định của người hướng dẫn và bộ quy tắc giám sát (C9, C10, C11)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..components import review, risk_detector
from ..components.state_rules import RULE_VERSION
from ..db import get_db
from .common import current_user, obj_info, project_tx, require_member, to_dict

router = APIRouter(prefix="/api")


@router.get("/projects/{pid}/signals")
def signals(pid: int, include_resolved: bool = False, db: Session = Depends(get_db)):
    q = select(m.SignalRecord).where(m.SignalRecord.project_id == pid)
    if not include_resolved:
        q = q.where(m.SignalRecord.resolved_at.is_(None))
    sev = {"high": 0, "warning": 1, "info": 2}
    out = [to_dict(f, exclude=("package",)) | {"object": f.package.get("object"),
                                                "state_basis": {k: f.package["state_basis"].get(k) for k in
                                                                ("ES", "RS", "OS", "verification", "reason")}}
           for f in db.scalars(q.order_by(m.SignalRecord.raised_at.desc()))]
    return sorted(out, key=lambda f: (f["resolved_at"] is not None, sev.get(f["severity"], 3)))


@router.get("/signals/{sid}")
def signal(sid: int, db: Session = Depends(get_db)):
    f = db.get(m.SignalRecord, sid)
    if not f:
        raise HTTPException(404)
    d = to_dict(f)
    d["decisions"] = [to_dict(x) | {"by": db.get(m.User, x.decided_by).full_name}
                      for x in db.scalars(select(m.Decision).where(m.Decision.signal_record_id == sid))]
    if f.reviewed_by:
        d["reviewed_by_name"] = db.get(m.User, f.reviewed_by).full_name
    # các phát hiện trước đó cùng quy tắc trên cùng đối tượng (vòng đời)
    d["history"] = [to_dict(x, exclude=("package",)) for x in db.scalars(select(m.SignalRecord).where(
        m.SignalRecord.project_id == f.project_id, m.SignalRecord.object_type == f.object_type, m.SignalRecord.object_id == f.object_id,
        m.SignalRecord.risk_flag == f.risk_flag, m.SignalRecord.id != f.id).order_by(m.SignalRecord.raised_at))]
    return d


class ReviewSignalIn(BaseModel):
    review_state: str  # CONFIRMED | REJECTED
    note: str = ""
    decision: str | None = None  # ACCEPT | REQUEST_EVIDENCE | ADJUST_PLAN | DISCUSS | DISMISS


@router.post("/signals/{sid}/review")
def review_signal(sid: int, body: ReviewSignalIn, db: Session = Depends(get_db), user: m.User = Depends(current_user)):
    f = db.get(m.SignalRecord, sid)
    if not f:
        raise HTTPException(404)
    require_member(db, f.project_id, user, "supervisor")
    if body.review_state not in ("CONFIRMED", "REJECTED"):
        raise HTTPException(422, "review_state phải là CONFIRMED hoặc REJECTED")
    if body.decision and body.decision not in review.DECISIONS:
        raise HTTPException(422, f"Quyết định không hợp lệ; chọn một trong: {', '.join(review.DECISIONS)}.")
    with project_tx(db, f.project_id):
        review.review_signal(db, f, user.id, body.review_state, body.note, body.decision)
    return signal(sid, db)


@router.get("/projects/{pid}/decisions")
def decisions(pid: int, db: Session = Depends(get_db)):
    return [to_dict(x) | {"by": db.get(m.User, x.decided_by).full_name, "object": obj_info(db, x.object_type, x.object_id)}
            for x in db.scalars(select(m.Decision).where(m.Decision.project_id == pid).order_by(m.Decision.decided_at.desc()))]


@router.get("/risk-policies")
def risk_policies(db: Session = Depends(get_db)):
    rs = risk_detector.active_policy(db)
    db.commit()
    return {"monitoring": to_dict(rs), "state_rule_version": RULE_VERSION}
