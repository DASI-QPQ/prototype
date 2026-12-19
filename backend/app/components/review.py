"""C11 – Review Interface, phần xử lý: ghi quyết định của người dùng.

Ba loại xem xét: liên kết bằng chứng, trạng thái OS và phát hiện. Mỗi thao tác ghi một Activity có tác nhân là người
thực hiện, để phân biệt kết luận của người với đầu ra của hệ thống.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import find_codes, now
from .locate import locate_best
from .plan_report_processor.aliases import add_alias
from .provenance import Run, agent_for_user, relate
from .trace_linker import create_link, evidence_for, needs_supervisor


DECISIONS = ("ACCEPT", "REQUEST_EVIDENCE", "ADJUST_PLAN", "DISCUSS", "DISMISS")


def can_review(link: m.TraceLink, role: str | None, action: str) -> bool:
    """SV chỉ rút được liên kết bằng chứng còn ở PROPOSED; liên kết đã có hiệu lực (kể cả do phép kiểm tự động sinh)
    chỉ GVHD gỡ được, nếu không SV có thể tự xoá bằng chứng phản bác."""
    return not needs_supervisor(link.link_type, role) or (action == "reject" and link.status == "PROPOSED")


def _alias_from_link(db: Session, link: m.TraceLink, user_id: int) -> None:
    """Liên kết issue/thẻ -> công việc được xác nhận: tiêu đề issue thành bí danh chờ xác nhận của công việc."""
    if link.source_type != "evidence" or link.target_type not in ("task", "milestone"):
        return
    ev = db.get(m.Evidence, link.source_id)
    art = db.get(m.Artifact, ev.artifact_id) if ev else None
    if art and art.type in ("issue", "board_card", "pull_request") and not find_codes(art.title):
        add_alias(db, link.project_id, (link.target_type, link.target_id), art.title, source="link", status="PROPOSED",
                  user_id=user_id, note=f"Tiêu đề {art.type} của liên kết đã xác nhận #{link.id}")


def review_link(db: Session, link: m.TraceLink, user_id: int, action: str, note: str = "") -> m.TraceLink:
    run = Run(db, link.project_id, "C11", "review_link", user_id=user_id, attrs={"action": action, "note": note})
    run.used("trace_link", link.id)
    if action == "confirm":
        link.status, link.confirmed_by, link.confirmed_at = "CONFIRMED", user_id, now()
        evt = "LinkConfirmed"
        _alias_from_link(db, link, user_id)
    elif action == "reextract":
        # DR7: trích lại Evidence ở phiên bản mới nhất rồi xác nhận; liên kết cũ được đóng, lịch sử giữ lại
        ev = db.get(m.Evidence, link.source_id)
        latest = db.scalar(select(m.ArtifactVersion).where(m.ArtifactVersion.artifact_id == ev.artifact_id)
                           .order_by(m.ArtifactVersion.occurred_at.desc(), m.ArtifactVersion.id.desc()).limit(1))
        art = db.get(m.Artifact, ev.artifact_id)
        q = " ".join(str(x) for x in ev.locator.values()) + " " + ev.excerpt[:300]
        loc = locate_best(art.type, art.group, latest.meta.get("path", art.title), latest.version, latest.content, q, latest.meta)
        nev = evidence_for(db, run, latest, loc)
        link.closed_at = now()
        nl = create_link(db, run, link.project_id, link.link_type, ("evidence", nev.id), (link.target_type, link.target_id),
                         status="CONFIRMED", method="MANUAL", rationale=(note or link.rationale) + " (trích lại ở phiên bản mới)",
                         confidence=link.confidence, confirmed_by=user_id)
        relate(db, link.project_id, "wasRevisionOf", "trace_link", nl.id, "trace_link", link.id)
        run.finish("LinkConfirmed", {"link_id": nl.id, "action": action, "replaces": link.id})
        return nl
    elif action == "reject":
        link.status = "REJECTED"
        evt = "LinkRejected"
    else:
        raise ValueError(action)
    relate(db, link.project_id, "wasAttributedTo", "trace_link", link.id, "agent", agent_for_user(db, user_id).id, bundle="reviewed")
    run.finish(evt, {"link_id": link.id, "action": action})
    return link


def review_state(db: Session, s: m.State, user_id: int, review: str, note: str = "") -> m.State:
    """Review State chỉ áp dụng cho State OS hiện hành của đúng đối tượng, không tổng hợp lên cấp trên."""
    run = Run(db, s.project_id, "C11", "review_state", user_id=user_id, attrs={"review": review})
    s.review, s.reviewed_by, s.review_note = review, user_id, note
    run.used("state", s.id)
    run.finish("ReviewRecorded", {"state_id": s.id, "review": review})
    return s


def review_signal(db: Session, f: m.SignalRecord, user_id: int, review_state: str, note: str = "",
                   decision: str | None = None) -> m.SignalRecord:
    run = Run(db, f.project_id, "C11", "review_signal", user_id=user_id, attrs={"review": review_state})
    f.review_state, f.reviewer_note, f.reviewed_by, f.reviewed_at = review_state, note, user_id, now()
    run.used("signal_record", f.id)
    relate(db, f.project_id, "wasAttributedTo", "signal_review", f.id, "agent", agent_for_user(db, user_id).id, bundle="reviewed")
    if decision:
        d = m.Decision(project_id=f.project_id, signal_record_id=f.id, object_type=f.object_type, object_id=f.object_id,
                       decision=decision, note=note, decided_by=user_id, decided_at=now())
        db.add(d)
        db.flush()
        run.generated("decision", d.id, bundle="reviewed")
        relate(db, f.project_id, "wasDerivedFrom", "decision", d.id, "signal_record", f.id, bundle="reviewed")
        relate(db, f.project_id, "wasAttributedTo", "decision", d.id, "agent", agent_for_user(db, user_id).id, bundle="reviewed")
    run.finish("ReviewRecorded", {"signal_record_id": f.id, "review": review_state, "decision": decision})
    return f
