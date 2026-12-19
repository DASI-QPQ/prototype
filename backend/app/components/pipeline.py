"""Luồng xử lý theo sự kiện (D4 Bảng 2.3). Sự kiện của một đề tài được xử lý tuần tự (tính xác định)."""
from __future__ import annotations

import threading
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import now
from . import action_generator, artifact_indexer, claim_verifier, risk_detector, state_analyzer, state_builder, trace_linker

_locks: dict[int, threading.Lock] = {}


def project_lock(project_id: int) -> threading.Lock:
    return _locks.setdefault(project_id, threading.Lock())


def monitor(db: Session, project_id: int) -> dict:
    """C8 -> C9 -> C10 trên State hiện hành. C10 chỉ chạy khi có phát hiện mới."""
    t = now()
    plan, _ = state_builder.plan_at(db, project_id, t)
    st = {(s.object_type, s.object_id, s.perspective): s for s in
          db.scalars(select(m.State).where(m.State.project_id == project_id, m.State.valid_to.is_(None)))}
    analyzer, dis, signals = state_analyzer.analyze(db, project_id, plan, st, t)
    detector, policy, new, resolved = risk_detector.detect(db, project_id, st, signals, analyzer, t)
    created = action_generator.generate(db, project_id, plan, st, dis, signals, detector, policy, new, resolved, t) if new else 0
    return {"created": created, "resolved": resolved}


def _tail(db: Session, project_id: int, cause: str, propose: bool = True, full: bool = False) -> dict:
    """C5 (đề xuất) -> C6 -> C7 (tăng dần, trừ khi full) -> C8 -> C9 -> C10."""
    out = {}
    if propose:
        out["proposed"] = len(trace_linker.propose_links(db, project_id))
    out["verified"] = len(claim_verifier.verify_project(db, project_id))
    out["state"] = (state_builder.recompute if full else state_builder.recompute_affected)(db, project_id, cause)
    out["monitoring"] = monitor(db, project_id)
    return out


def on_artifacts(db: Session, project_id: int, versions: list[m.ArtifactVersion], propose: bool = True) -> dict:
    """Có Artifact mới / phiên bản mới: C1 -> C3 -> C4 -> C5 -> C6 -> C7 -> C8 -> C9 -> C10."""
    artifact_indexer.index_versions(db, project_id, versions)
    res = {"collected": len(versions)}
    res["identifier_links"] = len(trace_linker.apply_identifier_rules(db, project_id, versions))
    res["recheck"] = trace_linker.recheck_links(db, project_id, versions)
    res["structured"] = len(trace_linker.run_structured_checks(db, project_id))
    res["mentions"] = len(trace_linker.propose_from_mentions(db, project_id, versions)) if propose else 0
    res.update(_tail(db, project_id, "ArtifactVersionCollected", propose))
    return res


def on_report(db: Session, project_id: int, propose: bool = True) -> dict:
    """Sinh viên nộp Report: C2 -> C4 -> C5 -> C6 -> C7 -> C8 -> C9 -> C10; rồi tạo State Snapshot."""
    res = {}
    res["proposed"] = len(trace_linker.propose_links(db, project_id)) if propose else 0
    res["verified"] = len(claim_verifier.verify_project(db, project_id))
    res["state"] = state_builder.recompute_affected(db, project_id, "ReportSubmitted")
    res["monitoring"] = monitor(db, project_id)
    state_builder.take_snapshot(db, project_id, "report")  # sau C8, để ảnh chụp giữ sai lệch của các State mới
    return res


def on_plan(db: Session, project_id: int) -> dict:
    trace_linker.run_structured_checks(db, project_id)
    return _tail(db, project_id, "PlanChanged", propose=False, full=True)


def on_link_review(db: Session, project_id: int) -> dict:
    """Người xác nhận hoặc bác bỏ liên kết: C11 -> C5 -> C6 -> C7 -> C8 -> C9 -> C10."""
    return _tail(db, project_id, "LinkReviewed", propose=False)


def tick(db: Session, project_id: int, snapshot_due: bool = True) -> dict:
    """Đến kỳ hoặc đến mốc: C7 -> C8 -> C9 -> C10. ES thay đổi theo thời gian dù không có sự kiện (State Engine §3.1)."""
    proj = db.get(m.Project, project_id)
    last = proj.last_computed_at
    t = now()
    res = {"state": state_builder.recompute(db, project_id, "DeadlineReached"),
           "monitoring": monitor(db, project_id)}
    if snapshot_due and last:
        for ms in db.scalars(select(m.Milestone).where(m.Milestone.project_id == project_id)):
            if last < ms.due_date <= t:
                state_builder.take_snapshot(db, project_id, "milestone_due", f"Tới hạn {ms.code}")
    return res


def needs_tick(db: Session, project_id: int, t: datetime | None = None) -> bool:
    """Có mốc thời gian (hạn / thời điểm bắt đầu) nào trôi qua kể từ lần tính trước không."""
    proj = db.get(m.Project, project_id)
    t = t or now()
    if not proj.last_computed_at:
        return True
    last = proj.last_computed_at
    pts = [ms.due_date for ms in db.scalars(select(m.Milestone).where(m.Milestone.project_id == project_id))]
    pts += [x for task in db.scalars(select(m.Task).where(m.Task.project_id == project_id))
            for x in (task.due_date, task.start_date) if x]
    pts += [proj.start_date, proj.end_date]
    return any(last < p <= t for p in pts) or (t - last).days >= 1
