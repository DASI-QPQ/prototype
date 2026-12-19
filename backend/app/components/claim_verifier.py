"""C6 – Claim Verifier (D4 §4.1; cơ chế kiểm chứng thông tin).

Với mỗi Atomic Claim: dùng các Trace Link CONFIRMED (không cần kiểm tra lại, Evidence còn phù hợp) giữa
Evidence và Atomic Claim/Acceptance Criterion; đánh giá hai chiều tách riêng:
  - chiều hỗ trợ: ủng hộ (supports/satisfies) hay bác bỏ (refutes/violates),
  - chiều đủ: tập bằng chứng đã phủ hết các phần cần kiểm chứng chưa (phần = tiêu chí của đối tượng).
Kết hợp theo D4 Bảng 4.2. Không có Evidence -> INSUFFICIENT (NO_EVIDENCE), không bao giờ là "sai" (LLR-05.3).
"""
from __future__ import annotations

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import confidence_level, now
from .provenance import Run, emit, relate

SRC_KINDS = {"github": "Kho mã nguồn (GitHub)", "gdrive": "Google Drive", "upload": "Nhập trực tiếp"}


def _valid_links(db: Session, project_id: int, target_type: str, target_id: int, types: tuple[str, ...]):
    q = (select(m.TraceLink, m.Evidence).join(m.Evidence, and_(m.TraceLink.source_type == "evidence",
                                                               m.TraceLink.source_id == m.Evidence.id))
         .where(m.TraceLink.project_id == project_id, m.TraceLink.target_type == target_type,
                m.TraceLink.target_id == target_id, m.TraceLink.link_type.in_(types),
                m.TraceLink.status == "CONFIRMED", m.TraceLink.closed_at.is_(None),
                m.TraceLink.needs_recheck.is_(False), m.Evidence.stale.is_(False)))
    return list(db.execute(q))


def missing_sources(db: Session, project_id: int) -> list[str]:
    """Nguồn dữ liệu chưa được tiếp nhận hoặc đang lỗi tại thời điểm kiểm chứng (LLR-05.6, NFR-05.1)."""
    conns = list(db.scalars(select(m.SourceConnection).where(m.SourceConnection.project_id == project_id)))
    ok = {c.kind for c in conns if c.status == "CONNECTED"}
    if "fixture" in ok:
        ok.add("github")
    out: list[str] = []
    for k in ("github", "gdrive"):
        if k in ok:
            continue
        c = next((c for c in conns if c.kind == k), None)
        out.append(f"{SRC_KINDS[k]}: " + (f"lỗi – {(c.last_error or '')[:80]}" if c and c.status == "ERROR" else "chưa kết nối"))
    return out


def verify_project(db: Session, project_id: int) -> list[m.VerificationResult]:
    run = Run(db, project_id, "C6", "verify", plan="verify-v1")
    srcs_missing = missing_sources(db, project_id)
    crits_by_task: dict[int, list[m.Criterion]] = {}
    crits_by_ms: dict[int, list[m.Criterion]] = {}
    for c in db.scalars(select(m.Criterion).where(m.Criterion.project_id == project_id)):
        if c.task_id:
            crits_by_task.setdefault(c.task_id, []).append(c)
        elif c.milestone_id:
            crits_by_ms.setdefault(c.milestone_id, []).append(c)
    q = (select(m.AtomicClaim, m.TraceLink).join(m.TraceLink, and_(m.TraceLink.source_type == "atomic_claim",
                                                                    m.TraceLink.source_id == m.AtomicClaim.id))
         .where(m.AtomicClaim.project_id == project_id, m.TraceLink.link_type == "reports_on",
                m.TraceLink.status == "CONFIRMED", m.TraceLink.closed_at.is_(None)))
    out = []
    for ac, rlink in db.execute(q):
        # các phần cần kiểm chứng
        if rlink.target_type == "criterion":
            parts = [db.get(m.Criterion, rlink.target_id)]
        elif rlink.target_type == "task":
            parts = crits_by_task.get(rlink.target_id, [])
        elif rlink.target_type == "milestone":
            tids = [t.id for t in db.scalars(select(m.Task).where(m.Task.milestone_id == rlink.target_id))]
            parts = crits_by_ms.get(rlink.target_id, []) + [c for t in tids for c in crits_by_task.get(t, [])]
        else:
            parts = []
        direct = _valid_links(db, project_id, "atomic_claim", ac.id, ("supports", "refutes"))
        d_sup = [(lk, ev) for lk, ev in direct if lk.link_type == "supports"]
        d_ref = [(lk, ev) for lk, ev in direct if lk.link_type == "refutes"]
        part_res = {}
        for p in parts:
            pl = _valid_links(db, project_id, "criterion", p.id, ("satisfies", "violates"))
            part_res[p.code] = ([x for x in pl if x[0].link_type == "satisfies"], [x for x in pl if x[0].link_type == "violates"])
        all_sup = d_sup + [x for s, _ in part_res.values() for x in s]
        all_ref = d_ref + [x for _, r in part_res.values() for x in r]
        conflict_parts = [c for c, (s, r) in part_res.items() if s and r]
        if (d_sup and d_ref) or conflict_parts:
            verdict, reason = "CONFLICTING", None
            why = ("Có cả bằng chứng ủng hộ và bác bỏ cho cùng một phần"
                   + (f" ({', '.join(conflict_parts)})" if conflict_parts else "") + "; hệ thống không tự chọn một bên.")
        elif all_ref and not all_sup:
            verdict, reason, why = "REFUTED", None, "Chỉ có bằng chứng bác bỏ."
        elif all_ref and all_sup:
            refuted = [c for c, (s, r) in part_res.items() if r]
            verdict, reason = "REFUTED", None
            why = f"Phần {', '.join(refuted) or 'nhận định'} bị bằng chứng bác bỏ, dù có phần khác được ủng hộ."
        elif all_sup:
            covered = [c for c, (s, _) in part_res.items() if s]
            missing = [c for c in part_res if c not in covered]
            if d_sup or not missing:
                verdict, reason, why = "SUPPORTED", None, "Bằng chứng ủng hộ phủ hết các phần cần kiểm chứng."
            else:
                verdict, reason = "INSUFFICIENT", "PARTIAL_SUPPORT"
                why = f"Mới có bằng chứng ủng hộ cho {', '.join(covered)}; còn thiếu: {', '.join(missing)}."
        else:
            verdict, reason, why = "INSUFFICIENT", "NO_EVIDENCE", "Chưa có bằng chứng liên kết; không kết luận là sai."
        used = all_sup + all_ref
        if used:
            conf = min(lk.confidence for lk, _ in used)
            if any(lk.method == "LLM" for lk, _ in used):
                conf = min(conf, 0.7)
        else:
            conf = 0.6 if not srcs_missing else 0.4
        covered = [c for c, (s, r) in part_res.items() if s or r]
        missing = [c for c in part_res if c not in covered]
        sup_ids = sorted({ev.id for _, ev in all_sup})
        ref_ids = sorted({ev.id for _, ev in all_ref})
        cur = db.scalar(select(m.VerificationResult).where(m.VerificationResult.atomic_claim_id == ac.id,
                                                           m.VerificationResult.invalidated_at.is_(None)))
        if cur and (cur.verdict, cur.reason, cur.supporting_evidence, cur.refuting_evidence) == (verdict, reason, sup_ids, ref_ids):
            continue
        vr = m.VerificationResult(project_id=project_id, atomic_claim_id=ac.id, verdict=verdict, reason=reason,
                                  confidence=round(conf, 2), confidence_level=confidence_level(conf), rationale=why,
                                  supporting_evidence=sup_ids, refuting_evidence=ref_ids, covered_parts=covered,
                                  missing_parts=missing, sources_missing=srcs_missing, verified_at=now(),
                                  activity_id=run.id)
        db.add(vr)
        db.flush()
        if cur:
            cur.invalidated_at = now()
            relate(db, project_id, "wasInvalidatedBy", "verification_result", cur.id, "activity", run.id)
        run.generated("verification_result", vr.id)
        run.used("atomic_claim", ac.id)
        for eid in sup_ids + ref_ids:
            run.used("evidence", eid)
        emit(db, project_id, "VerificationCompleted", {"atomic_claim_id": ac.id, "verdict": verdict, "result_id": vr.id},
             activity_id=run.id)
        out.append(vr)
    run.finish(None, results=len(out))
    return out
