"""C12 – Provenance & History Store (lớp nguồn gốc, xuyên suốt sáu lớp xử lý).

Giao diện ghi dùng chung cho mọi thành phần: mỗi lần chạy của một thành phần ghi đúng một
Activity (PROV) và một Event (nhật ký chỉ ghi thêm, hai trục thời gian).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import now

# Mười hai thành phần, sáu lớp (mục 5.3 của báo cáo): L1 Ingestion C1–C2, L2 Evidence C3–C6,
# L3 State Construction C7, L4 State Analysis C8, L5 Decision Support C9–C10, L6 Review C11; C12 xuyên suốt.
# C12 ghi lại các lần chạy của mười một thành phần kia nên không có Activity của riêng mình.
COMPONENT_AGENTS = {
    "C1": "C1 Artifact Collector",
    "C2": "C2 Plan & Report Processor",
    "C3": "C3 Artifact Indexer",
    "C4": "C4 Artifact Retriever",
    "C5": "C5 Trace Linker",
    "C6": "C6 Claim Verifier",
    "C7": "C7 State Builder",
    "C8": "C8 State Analyzer",
    "C9": "C9 Risk Detector",
    "C10": "C10 Action Generator",
    "C11": "C11 Review Interface",
    "C12": "C12 Provenance & History Store",
}


def agent_for_component(db: Session, comp: str) -> m.ProvAgent:
    return _agent(db, COMPONENT_AGENTS[comp], "software")


def agent_for_user(db: Session, user_id: int) -> m.ProvAgent:
    a = db.scalar(select(m.ProvAgent).where(m.ProvAgent.user_id == user_id))
    if a:
        return a
    u = db.get(m.User, user_id)
    a = m.ProvAgent(kind="person", name=f"user:{user_id}:{u.full_name if u else ''}", user_id=user_id)
    db.add(a)
    db.flush()
    return a


def agent_for_llm(db: Session, name: str) -> m.ProvAgent:
    return _agent(db, f"llm:{name}", "llm")


def _agent(db: Session, name: str, kind: str) -> m.ProvAgent:
    a = db.scalar(select(m.ProvAgent).where(m.ProvAgent.name == name))
    if not a:
        a = m.ProvAgent(kind=kind, name=name)
        db.add(a)
        db.flush()
    return a


class Run:
    """Ngữ cảnh một lần chạy thành phần: Activity + quan hệ used/wasGeneratedBy."""

    def __init__(self, db: Session, project_id: int | None, comp: str, type_: str,
                 user_id: int | None = None, plan: str | None = None, attrs: dict | None = None):
        self.db = db
        self.project_id = project_id
        agent = agent_for_user(db, user_id) if user_id else agent_for_component(db, comp)
        on_behalf = None
        if not user_id and comp in ("C5", "C6", "C7", "C8", "C9", "C10") and project_id:
            # actedOnBehalfOf: thành phần hệ thống chạy thay mặt giảng viên hướng dẫn của đề tài
            lect = db.scalar(select(m.ProjectMember).where(m.ProjectMember.project_id == project_id,
                                                          m.ProjectMember.role == "supervisor"))
            if lect:
                on_behalf = agent_for_user(db, lect.user_id).id
        self.activity = m.ProvActivity(project_id=project_id, type=type_, component=comp, agent_id=agent.id,
                                       on_behalf_of=on_behalf, plan=plan, started_at=now(), attrs=attrs or {})
        db.add(self.activity)
        db.flush()

    @property
    def id(self) -> int:
        return self.activity.id

    def used(self, obj_type: str, obj_id: int):
        self.relate("used", "activity", self.id, obj_type, obj_id)

    def generated(self, obj_type: str, obj_id: int, bundle: str = "observed"):
        self.relate("wasGeneratedBy", obj_type, obj_id, "activity", self.id, bundle=bundle)

    def informed_by(self, other: Run):
        """Lần chạy này dùng kết quả trung gian (không lưu thành thực thể) của lần chạy trước."""
        self.relate("wasInformedBy", "activity", self.id, "activity", other.id)

    def relate(self, relation: str, st: str, sid: int, ot: str, oid: int, bundle: str = "observed"):
        relate(self.db, self.project_id, relation, st, sid, ot, oid, bundle)

    def finish(self, event_type: str | None = None, payload: dict | None = None,
               occurred_at: datetime | None = None, **attrs) -> m.Event | None:
        self.activity.ended_at = now()
        if attrs:
            self.activity.attrs = {**(self.activity.attrs or {}), **attrs}
        ev = None
        if event_type and self.project_id:
            ev = emit(self.db, self.project_id, event_type, payload or {}, occurred_at=occurred_at, activity_id=self.id)
        self.db.flush()
        return ev


def relate(db: Session, project_id: int | None, relation: str, st: str, sid: int, ot: str, oid: int,
           bundle: str = "observed"):
    db.add(m.ProvRelation(project_id=project_id, relation=relation, subject_type=st, subject_id=sid,
                          object_type=ot, object_id=oid, bundle=bundle, recorded_at=now()))


def emit(db: Session, project_id: int, type_: str, payload: dict, occurred_at: datetime | None = None,
         activity_id: int | None = None, caused_by: int | None = None) -> m.Event:
    ev = m.Event(project_id=project_id, type=type_, occurred_at=occurred_at or now(), recorded_at=now(),
                 payload=payload, activity_id=activity_id, caused_by=caused_by)
    db.add(ev)
    db.flush()
    return ev
