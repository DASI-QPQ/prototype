"""API: báo cáo tiến độ (nguồn RS, C2)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..components import pipeline
from ..components.plan_report_processor import report as report_c
from ..components.plan_report_processor.plan import plan_items
from ..db import get_db
from .common import current_user, get_project, obj_info, project_tx, require_member, to_dict

router = APIRouter(prefix="/api")


def _report_view(db: Session, r: m.Report) -> dict:
    d = to_dict(r)
    d["author"] = db.get(m.User, r.author_id).full_name
    claims = []
    for c in db.scalars(select(m.Claim).where(m.Claim.report_id == r.id).order_by(m.Claim.position)):
        atoms = []
        for a in db.scalars(select(m.AtomicClaim).where(m.AtomicClaim.claim_id == c.id).order_by(m.AtomicClaim.id)):
            lk = db.scalar(select(m.TraceLink).where(m.TraceLink.source_type == "atomic_claim", m.TraceLink.source_id == a.id,
                                                     m.TraceLink.link_type == "reports_on", m.TraceLink.closed_at.is_(None)))
            vr = db.scalar(select(m.VerificationResult).where(m.VerificationResult.atomic_claim_id == a.id,
                                                              m.VerificationResult.invalidated_at.is_(None)))
            atoms.append({**to_dict(a), "target": obj_info(db, lk.target_type, lk.target_id) if lk else None,
                          "reports_on": to_dict(lk) if lk else None, "verification": to_dict(vr) if vr else None})
        claims.append({**to_dict(c), "atomic": atoms})
    d["claims"] = claims
    return d


@router.get("/projects/{pid}/reports")
def reports(pid: int, db: Session = Depends(get_db)):
    return [_report_view(db, r) for r in
            db.scalars(select(m.Report).where(m.Report.project_id == pid).order_by(m.Report.submitted_at.desc()))]


class ParseIn(BaseModel):
    content: str


@router.post("/projects/{pid}/reports/parse")
def parse_report(pid: int, body: ParseIn, db: Session = Depends(get_db)):
    get_project(db, pid)
    out = report_c.parse_report(db, pid, body.content)
    db.commit()
    return {"claims": out, "items": plan_items(db, pid)}


class ReportIn(BaseModel):
    period: str
    content: str
    claims: list[dict] | None = None


@router.post("/projects/{pid}/reports")
def submit_report(pid: int, body: ReportIn, db: Session = Depends(get_db), user: m.User = Depends(current_user)):
    get_project(db, pid)
    require_member(db, pid, user, "supervisee")
    if body.claims is None:  # C3: bản tách nhận định phải được SV xem lại trước khi nộp (Intake §4.4)
        raise HTTPException(422, "Cần gửi bản tách nhận định đã xem lại (lấy từ POST /reports/parse rồi chỉnh)")
    with project_tx(db, pid):
        rep = report_c.submit_report(db, pid, user.id, body.period, body.content, body.claims)
        res = pipeline.on_report(db, pid)
    return {"report": _report_view(db, rep), "pipeline": res}
