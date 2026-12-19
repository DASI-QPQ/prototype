"""Tiện ích dùng chung cho tầng API (C11 – Review Interface)."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .. import models as m
from ..components import pipeline
from ..db import get_db

OBJ_MODEL = {"project": m.Project, "goal": m.Goal, "milestone": m.Milestone, "task": m.Task, "criterion": m.Criterion}


def to_dict(o, exclude: tuple = ()) -> dict:
    d = {}
    for c in o.__table__.columns:
        if c.key in exclude or c.key == "embedding":
            continue
        v = getattr(o, c.key)
        d[c.key] = v.isoformat() if isinstance(v, datetime) else v
    return d


def current_user(x_user_id: int | None = Header(default=None), db: Session = Depends(get_db)) -> m.User:
    """Nguyên mẫu không có đăng nhập: giao diện gửi tài khoản đang chọn qua tiêu đề X-User-Id; mặc định là người hướng dẫn."""
    u = db.get(m.User, x_user_id) if x_user_id else None
    u = u or db.scalar(select(m.User).where(m.User.role == "supervisor").order_by(m.User.id).limit(1))
    if not u:
        raise HTTPException(503, "Chưa nạp kịch bản mẫu")
    return u


# Đối tượng nêu trong đường dẫn -> đề tài chứa nó (để kiểm tra quyền thành viên ở một chỗ cho mọi endpoint)
PATH_MODEL = {
    "states": m.State, "snapshots": m.StateSnapshot, "links": m.TraceLink,
    "signals": m.SignalRecord, "artifacts": m.Artifact, "artifact-versions": m.ArtifactVersion,
}


def _project_of_path(db: Session, request: Request) -> int | None:
    pp = request.path_params
    if "pid" in pp:
        return int(pp["pid"])
    route = request.scope.get("route")
    parts = (getattr(route, "path", "") or "").split("/")  # "", "api", "<collection>", "{id}", ...
    if len(parts) < 4:
        return None
    coll, key = parts[2], parts[3].strip("{}")
    if coll == "trace" and "otype" in pp:  # nút bất kỳ của đồ thị nguồn gốc: tìm qua quan hệ PROV
        otype, oid = pp["otype"], int(pp["oid"])
        return db.scalar(select(m.ProvRelation.project_id).where(or_(
            (m.ProvRelation.subject_type == otype) & (m.ProvRelation.subject_id == oid),
            (m.ProvRelation.object_type == otype) & (m.ProvRelation.object_id == oid))).limit(1)) or -1
    model = PATH_MODEL.get(coll)
    if model is None or key not in pp:
        return None
    o = db.get(model, int(pp[key]))
    if o is None:
        raise HTTPException(404, "Không tìm thấy")
    return o.project_id


def project_guard(request: Request, db: Session = Depends(get_db),
                  user: m.User = Depends(current_user)) -> m.User:
    """Phụ thuộc cấp router: endpoint của một đề tài chỉ dành cho thành viên đề tài đó."""
    pid = _project_of_path(db, request)
    if pid is not None:
        if pid == -1 or not db.get(m.ProjectMember, (pid, user.id)):
            if pid == -1 or db.get(m.Project, pid):
                raise HTTPException(403, "Người dùng không thuộc đề tài")
            raise HTTPException(404, "Không tìm thấy đề tài")
    return user


def get_project(db: Session, pid: int) -> m.Project:
    p = db.get(m.Project, pid)
    if not p:
        raise HTTPException(404, "Không tìm thấy đề tài")
    return p


def require_member(db: Session, pid: int, user: m.User, role: str | None = None) -> str:
    pm = db.get(m.ProjectMember, (pid, user.id))
    if not pm:
        raise HTTPException(403, "Người dùng không thuộc đề tài")
    if role and pm.role != role:
        raise HTTPException(403, f"Chức năng dành cho {'giảng viên' if role == 'supervisor' else 'sinh viên'}")
    return pm.role


@contextmanager
def project_tx(db: Session, pid: int):
    """Sự kiện của một đề tài được xử lý tuần tự (D4 §2.3); giao dịch được commit khi thành công."""
    with pipeline.project_lock(pid):
        try:
            yield
            db.commit()
        except Exception:
            db.rollback()
            raise


def obj_info(db: Session, otype: str, oid: int) -> dict:
    """Mô tả ngắn một đối tượng bất kỳ trong đồ thị truy vết."""
    o = None
    if otype in OBJ_MODEL:
        o = db.get(OBJ_MODEL[otype], oid)
        if not o:
            return {"type": otype, "id": oid, "code": f"{otype}:{oid}", "label": "(đã xóa khỏi kế hoạch)"}
        label = getattr(o, "title", None) or getattr(o, "name", None) or getattr(o, "description", "")
        return {"type": otype, "id": oid, "code": getattr(o, "code", "P"), "label": label}
    if otype == "atomic_claim":
        o = db.get(m.AtomicClaim, oid)
        return {"type": otype, "id": oid, "code": f"c{oid}", "label": o.text if o else ""}
    if otype == "evidence":
        o = db.get(m.Evidence, oid)
        if o:
            a = db.get(m.Artifact, o.artifact_id)
            return {"type": otype, "id": oid, "code": f"E{oid}", "label": f"{a.title} @ {o.artifact_version[:10]}",
                    "granularity": o.granularity}
    if otype == "artifact_version":
        o = db.get(m.ArtifactVersion, oid)
        if o:
            a = db.get(m.Artifact, o.artifact_id)
            return {"type": otype, "id": oid, "code": f"V{oid}", "label": f"{a.title} @ {o.version[:10]}"}
    if otype == "artifact":
        o = db.get(m.Artifact, oid)
        if o:
            return {"type": otype, "id": oid, "code": f"A{oid}", "label": o.title}
    if otype == "activity":
        o = db.get(m.ProvActivity, oid)
        if o:
            return {"type": otype, "id": oid, "code": f"{o.component}#{oid}", "label": o.type}
    if otype == "agent":
        o = db.get(m.ProvAgent, oid)
        if o:
            return {"type": otype, "id": oid, "code": o.kind, "label": o.name}
    if otype == "trace_link":
        o = db.get(m.TraceLink, oid)
        if o:
            return {"type": otype, "id": oid, "code": f"L{oid}", "label": f"{o.link_type} ({o.status}, {o.method})"}
    if otype == "verification_result":
        o = db.get(m.VerificationResult, oid)
        if o:
            return {"type": otype, "id": oid, "code": f"VR{oid}", "label": f"{o.verdict}{' / ' + o.reason if o.reason else ''}"}
    if otype == "state":
        o = db.get(m.State, oid)
        if o:
            tgt = obj_info(db, o.object_type, o.object_id)
            return {"type": otype, "id": oid, "code": f"{o.perspective}({tgt['code']})",
                    "label": o.progress + (f" / {o.verification}" if o.verification else "")}
    if otype == "signal_record":
        o = db.get(m.SignalRecord, oid)
        if o:
            return {"type": otype, "id": oid, "code": o.risk_flag, "label": o.title}
    if otype == "discrepancy":
        o = db.get(m.Discrepancy, oid)
        if o:
            return {"type": otype, "id": oid, "code": o.pair, "label": o.result}
    if otype == "report":
        o = db.get(m.Report, oid)
        if o:
            return {"type": otype, "id": oid, "code": f"R{oid}", "label": o.period}
    if otype == "decision":
        o = db.get(m.Decision, oid)
        if o:
            return {"type": otype, "id": oid, "code": f"D{oid}", "label": o.decision}
    if otype == "plan_version":
        o = db.get(m.PlanVersion, oid)
        if o:
            return {"type": otype, "id": oid, "code": f"PV{o.version_no}", "label": o.note or "Kế hoạch"}
    if otype == "state_snapshot":
        o = db.get(m.StateSnapshot, oid)
        if o:
            return {"type": otype, "id": oid, "code": f"S{oid}", "label": o.trigger}
    return {"type": otype, "id": oid, "code": f"{otype}:{oid}", "label": ""}


def resolve_code(db: Session, pid: int, code: str) -> tuple[str, int]:
    for model, t in ((m.Criterion, "criterion"), (m.Task, "task"), (m.Milestone, "milestone"), (m.Goal, "goal")):
        o = db.scalar(select(model).where(model.project_id == pid, model.code == code))
        if o:
            return t, o.id
    raise HTTPException(422, f"Mã {code} không có trong kế hoạch")


def link_view(db: Session, lk: m.TraceLink, with_evidence: bool = True) -> dict:
    d = to_dict(lk)
    d["source"] = obj_info(db, lk.source_type, lk.source_id)
    d["target"] = obj_info(db, lk.target_type, lk.target_id)
    if with_evidence and lk.source_type == "evidence":
        ev = db.get(m.Evidence, lk.source_id)
        if ev:
            art = db.get(m.Artifact, ev.artifact_id)
            av = db.get(m.ArtifactVersion, ev.artifact_version_id)
            d["evidence"] = {**to_dict(ev), "artifact": to_dict(art),
                             "version": {"id": av.id, "version": av.version, "occurred_at": av.occurred_at.isoformat(),
                                         "author": av.author_login, "deleted": av.deleted}}
    if lk.confirmed_by:
        u = db.get(m.User, lk.confirmed_by)
        d["confirmed_by_name"] = u.full_name if u else None
    return d
