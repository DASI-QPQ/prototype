"""API: sản phẩm của đề tài và nhập tệp trực tiếp (nguồn OS, C1)."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..components import artifact_collector, pipeline, trace_linker
from ..components.locate import infer_type
from ..components.provenance import Run
from ..core import now
from ..db import get_db
from .common import current_user, get_project, link_view, project_tx, require_member, resolve_code, to_dict

router = APIRouter(prefix="/api")


@router.get("/projects/{pid}/artifacts")
def artifacts(pid: int, db: Session = Depends(get_db)):
    out = []
    arts = list(db.scalars(select(m.Artifact).where(m.Artifact.project_id == pid).order_by(m.Artifact.created_at.desc())))
    vers: dict[int, list[m.ArtifactVersion]] = {}
    for v in db.scalars(select(m.ArtifactVersion).where(m.ArtifactVersion.project_id == pid)
                        .order_by(m.ArtifactVersion.occurred_at, m.ArtifactVersion.id)):
        vers.setdefault(v.artifact_id, []).append(v)
    nlinks = dict(db.execute(select(m.Evidence.artifact_id, func.count(m.TraceLink.id))
                             .join(m.TraceLink, (m.TraceLink.source_type == "evidence") & (m.TraceLink.source_id == m.Evidence.id))
                             .where(m.Evidence.project_id == pid, m.TraceLink.closed_at.is_(None),
                                    m.TraceLink.status != "REJECTED").group_by(m.Evidence.artifact_id)).all())
    for a in arts:
        vs = vers.get(a.id, [])
        last = vs[-1] if vs else None
        out.append({**to_dict(a), "versions": len(vs), "links": nlinks.get(a.id, 0),
                    "latest": {"id": last.id, "version": last.version, "occurred_at": last.occurred_at.isoformat(),
                               "author": last.author_login, "deleted": last.deleted} if last else None})
    return out


@router.get("/artifacts/{aid}")
def artifact(aid: int, db: Session = Depends(get_db)):
    a = db.get(m.Artifact, aid)
    if not a:
        raise HTTPException(404)
    vs = [to_dict(v, exclude=("content",)) for v in db.scalars(
        select(m.ArtifactVersion).where(m.ArtifactVersion.artifact_id == aid).order_by(m.ArtifactVersion.occurred_at.desc()))]
    links = [link_view(db, lk) for lk in db.scalars(
        select(m.TraceLink).join(m.Evidence, (m.TraceLink.source_type == "evidence") & (m.TraceLink.source_id == m.Evidence.id))
        .where(m.Evidence.artifact_id == aid).order_by(m.TraceLink.created_at.desc()))]
    return {**to_dict(a), "versions": vs, "links": links}


@router.get("/artifact-versions/{vid}")
def artifact_version(vid: int, db: Session = Depends(get_db)):
    v = db.get(m.ArtifactVersion, vid)
    if not v:
        raise HTTPException(404)
    a = db.get(m.Artifact, v.artifact_id)
    evs = [to_dict(e) for e in db.scalars(select(m.Evidence).where(m.Evidence.artifact_version_id == vid))]
    idx = db.get(m.ArtifactIndex, vid)
    return {**to_dict(v), "artifact": to_dict(a), "evidence": evs, "description": idx.description if idx else None}


class UploadTarget(BaseModel):
    code: str
    link_type: str = "satisfies"
    rationale: str = ""


# Loại có thể chọn khi nộp trực tiếp (LLR-01.6); ngày diễn ra (occurred_at) là ngày họp với biên bản họp.
UPLOAD_TYPES = ("meeting_minutes", "document", "dataset", "result_table", "experiment_log", "notebook", "slide", "source_file")


class UploadIn(BaseModel):
    title: str
    content: str
    type: str | None = None
    occurred_at: datetime | None = None
    targets: list[UploadTarget] = []


@router.post("/projects/{pid}/uploads")
def upload(pid: int, body: UploadIn, db: Session = Depends(get_db), user: m.User = Depends(current_user)):
    """Nhập trực tiếp (§4.4): nguồn gốc yếu hơn; người nộp có thể khai báo liên kết (MANUAL). Liên kết bằng chứng
    do SV khai chỉ ở PROPOSED, chờ GVHD xác nhận (LLR-04.6); GVHD khai hoặc liên kết relates_to thì CONFIRMED."""
    get_project(db, pid)
    role = require_member(db, pid, user)
    if any(tg.link_type not in trace_linker.DECLARABLE_LINKS for tg in body.targets):
        raise HTTPException(422, "Kiểu liên kết không hợp lệ")
    with project_tx(db, pid):
        run = Run(db, pid, "C1", "collect_upload", user_id=user.id)
        if body.type and body.type not in UPLOAD_TYPES:
            raise HTTPException(422, f"Loại tài liệu không hợp lệ; chọn một trong: {', '.join(UPLOAD_TYPES)}.")
        if body.occurred_at and body.occurred_at > now():
            raise HTTPException(422, "Ngày diễn ra không được ở tương lai.")
        t = body.type or infer_type(body.title)[0]
        v = artifact_collector.ingest_upload(db, run, pid, user_id=user.id, role=role, title=body.title, type_=t,
                                    content=body.content, occurred_at=body.occurred_at or now())
        run.finish(None)
        if not v:
            raise HTTPException(409, "Nội dung trùng phiên bản đã lưu; không tạo phiên bản mới.")
        res = pipeline.on_artifacts(db, pid, [v], propose=not body.targets)
        for tg in body.targets:
            trace_linker.manual_link(db, pid, user.id, v, resolve_code(db, pid, tg.code), tg.link_type,
                               tg.rationale or f"{user.full_name} khai báo khi nộp", tg.rationale, role=role)
        if body.targets:
            res = pipeline.on_link_review(db, pid)
    return {"version_id": v.id, "pipeline": res}
