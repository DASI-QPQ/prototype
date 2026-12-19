"""API: liên kết bằng chứng (C5, C11) và kết quả kiểm chứng (C6)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..components import pipeline, review, trace_linker
from ..db import get_db
from ..llm.base import get_llm
from .common import current_user, link_view, obj_info, project_tx, require_member, resolve_code, to_dict

router = APIRouter(prefix="/api")


@router.get("/projects/{pid}/links")
def links(pid: int, status: str | None = None, target_type: str | None = None, target_id: int | None = None,
          include_closed: bool = False, db: Session = Depends(get_db)):
    q = select(m.TraceLink).where(m.TraceLink.project_id == pid)
    if status:
        q = q.where(m.TraceLink.status == status)
    if target_type:
        q = q.where(m.TraceLink.target_type == target_type)
    if target_id:
        q = q.where(m.TraceLink.target_id == target_id)
    if not include_closed:
        q = q.where(m.TraceLink.closed_at.is_(None))
    return [link_view(db, lk) for lk in db.scalars(q.order_by(m.TraceLink.created_at.desc(), m.TraceLink.id.desc()))]


class ReviewLinkIn(BaseModel):
    action: str  # confirm | reject | reextract
    note: str = ""


@router.post("/links/{lid}/review")
def review_link(lid: int, body: ReviewLinkIn, db: Session = Depends(get_db), user: m.User = Depends(current_user)):
    lk = db.get(m.TraceLink, lid)
    if not lk:
        raise HTTPException(404)
    role = require_member(db, lk.project_id, user)
    if body.action not in ("confirm", "reject", "reextract"):
        raise HTTPException(422, "action không hợp lệ")
    with project_tx(db, lk.project_id):
        db.refresh(lk)  # trạng thái có thể đã đổi trong lúc chờ khóa đề tài
        if not review.can_review(lk, role, body.action):
            raise HTTPException(403, "Liên kết bằng chứng (ủng hộ/phản bác) chỉ được giảng viên xác nhận hoặc gỡ bỏ")
        nl = review.review_link(db, lk, user.id, body.action, body.note)
        res = pipeline.on_link_review(db, lk.project_id)
    return {"link": link_view(db, nl), "pipeline": res}


class ManualLinkIn(BaseModel):
    version_id: int
    target_code: str
    link_type: str
    rationale: str
    excerpt_query: str = ""


@router.post("/projects/{pid}/links")
def manual_link(pid: int, body: ManualLinkIn, db: Session = Depends(get_db), user: m.User = Depends(current_user)):
    role = require_member(db, pid, user)
    if body.link_type not in trace_linker.DECLARABLE_LINKS:
        raise HTTPException(422, "Kiểu liên kết không hợp lệ")
    v = db.get(m.ArtifactVersion, body.version_id)
    if not v or v.project_id != pid:
        raise HTTPException(404, "Không tìm thấy phiên bản Artifact")
    with project_tx(db, pid):
        lk = trace_linker.manual_link(db, pid, user.id, v, resolve_code(db, pid, body.target_code), body.link_type,
                                body.rationale, body.excerpt_query, role=role)
        res = pipeline.on_link_review(db, pid)
    return {"link": link_view(db, lk), "pipeline": res}


@router.post("/projects/{pid}/links/propose")
def propose(pid: int, db: Session = Depends(get_db)):
    with project_tx(db, pid):
        n = len(trace_linker.propose_links(db, pid))
        res = pipeline.on_link_review(db, pid)
        stopped = trace_linker.proposal_stopped(db, pid)
    # stopped: có cặp chưa hỏi được LLM, giao diện không được báo như đã xét hết
    return {"proposed": n, "stopped": stopped, "llm_status": get_llm().status(), "pipeline": res}


# ------------------------------------------------------------------ kết quả kiểm chứng
@router.get("/projects/{pid}/verifications")
def verifications(pid: int, include_history: bool = False, db: Session = Depends(get_db)):
    q = select(m.VerificationResult).where(m.VerificationResult.project_id == pid)
    if not include_history:
        q = q.where(m.VerificationResult.invalidated_at.is_(None))
    out = []
    for vr in db.scalars(q.order_by(m.VerificationResult.verified_at.desc())):
        ac = db.get(m.AtomicClaim, vr.atomic_claim_id)
        lk = db.scalar(select(m.TraceLink).where(m.TraceLink.source_type == "atomic_claim", m.TraceLink.source_id == ac.id,
                                                 m.TraceLink.link_type == "reports_on"))
        ev = lambda ids: [obj_info(db, "evidence", i) for i in ids]
        out.append({**to_dict(vr), "claim": to_dict(ac), "target": obj_info(db, lk.target_type, lk.target_id) if lk else None,
                    "supporting": ev(vr.supporting_evidence), "refuting": ev(vr.refuting_evidence)})
    return out
