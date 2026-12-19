"""C10 – Action Generator (D4 Chương 5; tài liệu Decision Support).

Mỗi quy tắc khớp thành một phát hiện (SignalRecord) kèm hành động đề xuất và gói căn cứ truy vết được (Bảng 5.4). Hành
động đề xuất lấy nguyên văn từ quy tắc. LLM chỉ diễn giải trong phạm vi gói căn cứ và được đánh dấu là gợi ý; LLM lỗi
thì phần diễn giải để trống, phát hiện vẫn được nêu.
"""
from __future__ import annotations

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from .. import models as m
from ..config import settings
from ..core import LOCAL_TZ, iso
from ..llm.base import LLMError, get_llm
from .claim_verifier import missing_sources
from .provenance import Run, relate
from .state_analyzer import descendants

LIMIT_BY_VER = {
    "INSUFFICIENT": "Thiếu bằng chứng không đồng nghĩa với công việc chưa được thực hiện; hệ thống không kết luận báo cáo sai (Nguyên tắc 1).",
    "CONFLICTING": "Hệ thống không tự chọn một bên khi bằng chứng mâu thuẫn; cần giảng viên xác minh các nguồn.",
    "REFUTED": "Kết luận chỉ dựa trên bằng chứng hiện có trong phạm vi truy xuất; không phải đánh giá năng lực sinh viên (LLR-09.3).",
}


def suggest_action(rule: dict) -> str:
    """C10: hành động đề xuất lấy nguyên văn từ quy tắc đã khớp, không do LLM sinh."""
    return rule["suggested_action"]


def _ev_dict(lk, ev, av, art, codes) -> dict:
    return {"link_id": lk.id, "link_type": lk.link_type, "status": lk.status, "method": lk.method,
            "rule_code": lk.rule_code, "confidence_level": lk.confidence_level, "needs_recheck": lk.needs_recheck,
            "rationale": lk.rationale, "target": codes.get((lk.target_type, lk.target_id), f"{lk.target_type}:{lk.target_id}"),
            "evidence_id": ev.id, "excerpt": ev.excerpt[:700], "granularity": ev.granularity, "locator": ev.locator,
            "stale": ev.stale, "artifact": {"id": art.id, "title": art.title, "type": art.type, "uri": art.uri, "source": art.source},
            "version": av.version, "version_id": av.id, "occurred_at": iso(av.occurred_at), "captured_at": iso(ev.captured_at),
            "author": av.author_login}


def build_package(db, project_id, plan, key, rule, st, dis, signal, codes, srcs_missing, n_artifacts, pending_links, t,
                  rules_version) -> dict:
    evs = [_ev_dict(lk, ev, av, art, codes) for lk, ev, av, art in signal["ev"]]
    confirmed = [e for e in evs if e["status"] == "CONFIRMED" and not e["needs_recheck"] and not e["stale"]]
    crit_keys = [k for k in descendants(plan, key) if k[0] == "criterion"]
    covered = {e["target"] for e in confirmed if e["link_type"] in ("satisfies", "violates")}
    missing = [codes[k] for k in crit_keys if codes[k] not in covered]
    # nhận định nguyên tử nói tới đối tượng hoặc cấp dưới, kèm kết quả kiểm chứng hiện hành
    tkeys = [key] + descendants(plan, key)
    claims = []
    if tkeys:
        conds = [and_(m.TraceLink.target_type == a, m.TraceLink.target_id == b) for a, b in tkeys]
        q = (select(m.AtomicClaim, m.TraceLink, m.Claim, m.Report)
             .join(m.TraceLink, and_(m.TraceLink.source_type == "atomic_claim", m.TraceLink.source_id == m.AtomicClaim.id))
             .join(m.Claim, m.Claim.id == m.AtomicClaim.claim_id).join(m.Report, m.Report.id == m.Claim.report_id)
             .where(m.TraceLink.link_type == "reports_on", m.TraceLink.status == "CONFIRMED",
                    m.TraceLink.closed_at.is_(None), or_(*conds))
             .order_by(m.TraceLink.id))
        for ac, lk, cl, rep in db.execute(q):
            vr = db.scalar(select(m.VerificationResult).where(m.VerificationResult.atomic_claim_id == ac.id,
                                                              m.VerificationResult.invalidated_at.is_(None)))
            claims.append({"atomic_claim_id": ac.id, "text": ac.text, "reported_progress": ac.reported_progress,
                           "target": codes.get((lk.target_type, lk.target_id)), "report_id": rep.id, "period": rep.period,
                           "verification": vr.verdict if vr else None, "reason": vr.reason if vr else None,
                           "confidence_level": vr.confidence_level if vr else None, "verification_id": vr.id if vr else None,
                           "rationale": vr.rationale if vr else None})
    S = {p: st[(key[0], key[1], p)] for p in ("ES", "RS", "OS")}
    limits = [f"Phạm vi: {n_artifacts} Artifact của đề tài, dữ liệu tới {t.astimezone(LOCAL_TZ).strftime('%d/%m/%Y %H:%M')}."]
    if srcs_missing:
        limits.append("Nguồn chưa tiếp nhận: " + "; ".join(srcs_missing) + ".")
    if S["OS"].verification_reason == "GOAL_NOT_ASSESSED":
        limits.append("Mọi Milestone đã hoàn thành theo bằng chứng, nhưng hoàn thành kế hoạch không đồng nghĩa với đạt "
                      "mục tiêu; Goal chưa có tiêu chí đo kết quả nên hệ thống không kết luận về mức đạt (GA2).")
    elif S["OS"].verification in LIMIT_BY_VER:
        limits.append(LIMIT_BY_VER[S["OS"].verification])
    if pending_links:
        limits.append(f"Có {pending_links} liên kết đề xuất (PROPOSED) chưa được xác nhận nên chưa được dùng cho OS.")
    if rule["code"] == "MR14":
        limits.append(f"Trong {settings.period_days} ngày gần nhất: {signal['extra']['commits']} commit, "
                      f"{signal['extra']['completions']} tiêu chí chuyển sang COMPLETED theo bằng chứng.")
    return {
        "object": {"type": key[0], "id": key[1], "code": codes[key], "label": plan.label(key)},
        "risk": {"flag": rule["code"], "title": rule["title"], "severity": rule["severity"]},
        "rule": {"code": rule["code"], "version": rules_version, "condition": rule["when"], "source": rule["source"],
                 "hit_policy": "COLLECT"},
        "signals": signal["sig"],
        "state_basis": {
            "ES": S["ES"].progress, "RS": S["RS"].progress, "OS": S["OS"].progress,
            "verification": S["OS"].verification, "reason": S["OS"].verification_reason,
            "states": {p: {"id": s.id, "rule": s.rule, "valid_from": iso(s.valid_from), "note": s.note} for p, s in S.items()},
            "discrepancies": {pair: {"result": d.result, "id": d.id} for pair in ("ES-RS", "ES-OS", "RS-OS")
                              if (d := dis.get((key[0], key[1], pair)))},
        },
        "evidence_basis": {
            "supporting": [e for e in confirmed if e["link_type"] in ("satisfies", "supports")],
            "refuting": [e for e in confirmed if e["link_type"] in ("violates", "refutes")],
            "related": [e for e in confirmed if e["link_type"] == "relates_to"],
            "pending_or_recheck": [e for e in evs if e not in confirmed],
            "missing": missing,
            "claims": claims,
        },
        "limits": limits,
        "suggested_action": suggest_action(rule),
        "generated_at": iso(t),
    }


def _interpret(signals: list[m.SignalRecord]) -> int:
    """Lời diễn giải của LLM cho phát hiện từ mức cảnh báo. -> số phát hiện chưa diễn giải được."""
    todo = [f for f in signals if f.severity != "info"]
    llm, failed = get_llm(), 0
    for i, f in enumerate(todo):
        try:
            f.llm_interpretation = llm.interpret_signal(f.package)
        except LLMError as e:
            if e.unavailable:
                return failed + len(todo) - i
            failed += 1
    return failed


def generate(db: Session, project_id: int, plan, st: dict, dis: dict, signals: dict, detector: Run, policy: dict,
             new: list, resolved: int, t) -> int:
    """Chạy C10: ghi phát hiện mới. -> số phát hiện đã ghi"""
    codes = {k: plan.get(k).get("code", "P") for k in plan.keys()}
    run = Run(db, project_id, "C10", "generate_actions", plan=policy["version"])
    run.informed_by(detector)
    srcs_missing = missing_sources(db, project_id)
    n_artifacts = db.scalar(select(func.count(m.Artifact.id)).where(m.Artifact.project_id == project_id)) or 0
    pending_links = db.scalar(select(func.count(m.TraceLink.id)).where(m.TraceLink.project_id == project_id,
                                                                       m.TraceLink.status == "PROPOSED",
                                                                       m.TraceLink.closed_at.is_(None))) or 0
    created = []
    for key, rule, basis in new:
        pkg = build_package(db, project_id, plan, key, rule, st, dis, signals[key], codes, srcs_missing,
                            n_artifacts, pending_links, t, policy["version"])
        f = m.SignalRecord(project_id=project_id, object_type=key[0], object_id=key[1], risk_flag=rule["code"],
                           rule_version=policy["version"], severity=rule["severity"], title=rule["title"],
                           suggested_action=suggest_action(rule), package=pkg, basis_key=basis, raised_at=t)
        db.add(f)
        db.flush()
        run.generated("signal_record", f.id)
        for p in ("ES", "RS", "OS"):
            relate(db, project_id, "wasDerivedFrom", "signal_record", f.id, "state", st[(key[0], key[1], p)].id)
        for pair in ("ES-RS", "ES-OS", "RS-OS"):
            if (d := dis.get((key[0], key[1], pair))):
                relate(db, project_id, "wasDerivedFrom", "signal_record", f.id, "discrepancy", d.id)
        created.append(f)
    failed = _interpret(created)
    run.finish("SignalRaised", {"created": [f.id for f in created], "resolved": resolved},
               **({"llm_failed": failed} if failed else {}))
    return len(created)
