"""API: trạng thái ba góc nhìn (C7), sai lệch và độ phủ (C8), ảnh chụp trạng thái."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..components import pipeline, review, state_analyzer, state_builder
from ..components.state_rules import PAIRS, PlanView, compare
from ..db import get_db
from .common import current_user, get_project, link_view, obj_info, project_tx, require_member, to_dict

router = APIRouter(prefix="/api")


def _parse_t(at: str | None) -> datetime | None:
    if not at:
        return None
    t = datetime.fromisoformat(at.replace("Z", "+00:00"))
    return t


@router.get("/projects/{pid}/states")
def states(pid: int, at: str | None = None, mode: str = "known", db: Session = Depends(get_db)):
    """mode=known: "như đã biết lúc t" (State Store); mode=preview: "trạng thái tại t" (tính lại, không lưu)."""
    get_project(db, pid)
    t = _parse_t(at)
    if mode == "preview" and t:
        return state_builder.preview_at(db, pid, t)
    res = state_builder.state_table(db, pid, t)
    res["mode"] = "as_known_at" if t else "current"
    return res


@router.get("/projects/{pid}/coverage")
def coverage(pid: int, at: str | None = None, db: Session = Depends(get_db)):
    """Công việc và tiêu chí chưa có sản phẩm nào được liên kết (LLR-04.5), như đã biết lúc t."""
    get_project(db, pid)
    return state_analyzer.coverage(db, pid, _parse_t(at))


@router.get("/projects/{pid}/timeline")
def timeline(pid: int, db: Session = Depends(get_db)):
    """Các mốc để kéo thanh thời gian: sự kiện, hạn mốc, báo cáo."""
    p = get_project(db, pid)
    pts = []
    for e in db.scalars(select(m.Event).where(m.Event.project_id == pid, m.Event.type.in_(
            ("ReportSubmitted", "PlanChanged", "SnapshotTaken", "SignalRaised"))).order_by(m.Event.recorded_at)):
        pts.append({"t": e.recorded_at.isoformat(), "kind": e.type, "payload": e.payload})
    for ms in db.scalars(select(m.Milestone).where(m.Milestone.project_id == pid)):
        pts.append({"t": ms.due_date.isoformat(), "kind": "MilestoneDue", "payload": {"code": ms.code}})
    first = db.scalar(select(m.Event.recorded_at).where(m.Event.project_id == pid).order_by(m.Event.recorded_at).limit(1))
    return {"start": (first or p.start_date).isoformat(), "end": p.end_date.isoformat(),
            "last_computed_at": p.last_computed_at.isoformat() if p.last_computed_at else None, "points": pts}


def _state_view(db: Session, s: m.State) -> dict:
    d = to_dict(s)
    inp = s.inputs or {}
    d["object"] = obj_info(db, s.object_type, s.object_id)
    d["input_claims"] = [{**to_dict(db.get(m.AtomicClaim, i)),
                          "verification": (lambda v: to_dict(v) if v else None)(db.scalar(
                              select(m.VerificationResult).where(m.VerificationResult.atomic_claim_id == i)
                              .order_by(m.VerificationResult.verified_at.desc()).limit(1)))}
                         for i in inp.get("atomic_claims", []) if db.get(m.AtomicClaim, i)]
    lids = inp.get("support_links", []) + inp.get("refute_links", []) + inp.get("relates_to", [])
    d["input_links"] = [link_view(db, db.get(m.TraceLink, i)) for i in lids if db.get(m.TraceLink, i)]
    vids = inp.get("support_verifications", []) + inp.get("refute_verifications", [])
    d["input_verifications"] = []
    for i in vids:
        vr = db.get(m.VerificationResult, i)
        if vr:
            d["input_verifications"].append({**to_dict(vr), "claim": to_dict(db.get(m.AtomicClaim, vr.atomic_claim_id))})
    d["input_children"] = [obj_info(db, t, i) for t, i in inp.get("children", [])]
    if s.reviewed_by:
        d["reviewed_by_name"] = db.get(m.User, s.reviewed_by).full_name
    return d


@router.get("/states/{sid}")
def state(sid: int, db: Session = Depends(get_db)):
    s = db.get(m.State, sid)
    if not s:
        raise HTTPException(404)
    return _state_view(db, s)


@router.get("/projects/{pid}/objects/{otype}/{oid}")
def object_detail(pid: int, otype: str, oid: int, db: Session = Depends(get_db)):
    """Chi tiết một đối tượng: lịch sử State ba góc nhìn, sai lệch, nhận định, bằng chứng, phát hiện."""
    hist = list(db.scalars(select(m.State).where(m.State.project_id == pid, m.State.object_type == otype,
                                                 m.State.object_id == oid).order_by(m.State.valid_from, m.State.id)))
    cur = {s.perspective: _state_view(db, s) for s in hist if s.valid_to is None}
    discs = [to_dict(d) for d in db.scalars(select(m.Discrepancy).where(
        m.Discrepancy.project_id == pid, m.Discrepancy.object_type == otype, m.Discrepancy.object_id == oid)
        .order_by(m.Discrepancy.valid_from))]
    lks = [link_view(db, lk) for lk in db.scalars(select(m.TraceLink).where(
        m.TraceLink.project_id == pid, m.TraceLink.target_type == otype, m.TraceLink.target_id == oid)
        .order_by(m.TraceLink.created_at.desc()))]
    signals = [to_dict(f, exclude=("package",)) for f in db.scalars(select(m.SignalRecord).where(
        m.SignalRecord.project_id == pid, m.SignalRecord.object_type == otype, m.SignalRecord.object_id == oid)
        .order_by(m.SignalRecord.raised_at.desc()))]
    plan, _ = state_builder.plan_at(db, pid)
    info = obj_info(db, otype, oid)
    try:
        o = plan.get((otype, oid))
        if otype in ("task", "milestone", "criterion"):
            s_, d_, notes = plan.dates((otype, oid))
            info.update(start=s_.isoformat(), due=d_.isoformat(), date_notes=notes)
        info["plan"] = o
        info["children"] = [obj_info(db, *c) for c in plan.children((otype, oid))]
    except (KeyError, StopIteration):
        pass
    return {"object": info, "current": cur,
            "history": [to_dict(s, exclude=("inputs",)) for s in hist], "discrepancies": discs, "links": lks,
            "signals": signals}


class ReviewStateIn(BaseModel):
    review: str  # CONFIRMED | REJECTED | PENDING
    note: str = ""


@router.post("/states/{sid}/review")
def review_state(sid: int, body: ReviewStateIn, db: Session = Depends(get_db), user: m.User = Depends(current_user)):
    s = db.get(m.State, sid)
    if not s or s.perspective != "OS" or s.valid_to is not None:
        raise HTTPException(422, "Chỉ xem xét được State OS hiện hành")
    require_member(db, s.project_id, user, "supervisor")
    if body.review not in ("CONFIRMED", "REJECTED", "PENDING"):
        raise HTTPException(422, "review phải là CONFIRMED, REJECTED hoặc PENDING")
    with project_tx(db, s.project_id):
        review.review_state(db, s, user.id, body.review, body.note)
    return _state_view(db, s)


@router.get("/projects/{pid}/discrepancies")
def discrepancies(pid: int, db: Session = Depends(get_db)):
    out = []
    for d in db.scalars(select(m.Discrepancy).where(m.Discrepancy.project_id == pid, m.Discrepancy.valid_to.is_(None))):
        a, b = db.get(m.State, d.state_a_id), db.get(m.State, d.state_b_id)
        out.append({**to_dict(d), "object": obj_info(db, d.object_type, d.object_id),
                    "a": {"id": a.id, "perspective": a.perspective, "progress": a.progress},
                    "b": {"id": b.id, "perspective": b.perspective, "progress": b.progress}})
    return out


# ------------------------------------------------------------------ State Snapshot
@router.get("/projects/{pid}/snapshots")
def snapshots(pid: int, db: Session = Depends(get_db)):
    return [to_dict(s, exclude=("state_ids", "discrepancy_ids")) | {"n_states": len(s.state_ids)}
            for s in db.scalars(select(m.StateSnapshot).where(m.StateSnapshot.project_id == pid)
                                .order_by(m.StateSnapshot.taken_at))]


class SnapIn(BaseModel):
    note: str = ""


@router.post("/projects/{pid}/snapshots")
def take_snapshot(pid: int, body: SnapIn, db: Session = Depends(get_db)):
    with project_tx(db, pid):
        pipeline.tick(db, pid, snapshot_due=False)
        s = state_builder.take_snapshot(db, pid, "on_demand", body.note)
    return to_dict(s)


def _snapshot_rows(db: Session, snap: m.StateSnapshot) -> dict:
    sts = {(s.object_type, s.object_id, s.perspective): s for s in
           db.scalars(select(m.State).where(m.State.id.in_(snap.state_ids or [-1])))}
    pv = db.get(m.PlanVersion, snap.plan_version_id) if snap.plan_version_id else None
    plan = PlanView.from_json(pv.plan, pv.version_no) if pv else None
    rows = []
    keys = state_builder._ordered(plan) if plan else []
    for key, depth, parent in keys:
        row = {"type": key[0], "id": key[1], "code": plan.get(key).get("code", "P"), "label": plan.label(key), "depth": depth}
        for p in ("ES", "RS", "OS"):
            s = sts.get((key[0], key[1], p))
            row[p] = {"id": s.id, "progress": s.progress, "verification": s.verification, "reason": s.verification_reason,
                      "rule": s.rule, "review": s.review} if s else None
        row["discrepancies"] = {f"{a}-{b}": compare(row[a]["progress"], row[b]["progress"]) if row[a] and row[b] else None
                                for a, b in PAIRS}
        rows.append(row)
    return {**to_dict(snap), "plan_version": pv.version_no if pv else None, "rows": rows}


@router.get("/snapshots/{sid}")
def snapshot(sid: int, db: Session = Depends(get_db)):
    s = db.get(m.StateSnapshot, sid)
    if not s:
        raise HTTPException(404)
    return _snapshot_rows(db, s)


@router.get("/projects/{pid}/snapshots/compare")
def compare_snapshots(pid: int, a: int, b: int, db: Session = Depends(get_db)):
    sa, sb = db.get(m.StateSnapshot, a), db.get(m.StateSnapshot, b)
    if not sa or not sb or {sa.project_id, sb.project_id} != {pid}:  # ảnh chụp đề tài khác: như không tồn tại
        raise HTTPException(404, "Không tìm thấy ảnh chụp")
    ra, rb = _snapshot_rows(db, sa), _snapshot_rows(db, sb)
    ia = {(r["type"], r["id"]): r for r in ra["rows"]}
    changes = []
    for r in rb["rows"]:
        old = ia.get((r["type"], r["id"]))
        for p in ("ES", "RS", "OS"):
            x = old[p] if old else None
            y = r[p]
            sig = lambda s: (s["progress"], s.get("verification")) if s else None
            if sig(x) != sig(y):
                changes.append({"type": r["type"], "id": r["id"], "code": r["code"], "label": r["label"], "perspective": p,
                                "from": x, "to": y})
    return {"a": {k: v for k, v in ra.items() if k != "rows"}, "b": {k: v for k, v in rb.items() if k != "rows"},
            "changes": changes}
