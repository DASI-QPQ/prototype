"""C2 – tiếp nhận báo cáo tiến độ.

LLM tách báo cáo thành nhận định nguyên tử, suy mức tiến triển được báo cáo và mục kế hoạch liên quan. Sinh viên xem
lại, sửa rồi mới nộp; báo cáo bất biến sau khi nộp -> nguồn của RS.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ... import models as m
from ...core import find_codes, now
from ...llm.base import PROMPT_VERSIONS, get_llm
from ..provenance import Run, agent_for_user, relate
from ..trace_linker import create_link
from .aliases import resolve_mention
from .plan import plan_items


def parse_report(db: Session, project_id: int, content: str) -> list[dict]:
    """Bản nháp để sinh viên xem lại (Intake §4.4)."""
    llm = get_llm()
    run = Run(db, project_id, "C2", "decompose_claims", plan=PROMPT_VERSIONS["decompose"], attrs={"llm": llm.name})
    out = llm.decompose_report(content, plan_items(db, project_id))
    for c in out:
        for a in c["atomic"]:
            a["explicit_code"] = bool(a.get("target_code") and a["target_code"] in find_codes(c["text"] + " " + a["text"]))
            if not a.get("target_code"):
                r = resolve_mention(db, project_id, a["text"])
                if r["best"] and r["best"]["via"] == "alias" and not r["ambiguous"]:
                    a["target_code"] = r["best"]["code"]
                    a["resolved_by"] = f"bí danh “{r['best']['matched']}”"
    run.finish(None, claims=len(out))
    return out


def _resolve_target(db: Session, project_id: int, code: str | None) -> tuple[str, int] | None:
    if not code:
        return None
    for model, t in ((m.Criterion, "criterion"), (m.Task, "task"), (m.Milestone, "milestone"), (m.Goal, "goal")):
        o = db.scalar(select(model).where(model.project_id == project_id, model.code == code))
        if o:
            return t, o.id
    return None


def submit_report(db: Session, project_id: int, author_id: int, period: str, content: str,
                  claims: list[dict] | None = None, submitted_at: datetime | None = None) -> m.Report:
    claims = claims if claims is not None else parse_report(db, project_id, content)
    by_llm = any(not a.get("manual") for c in claims for a in c.get("atomic", []))
    run = Run(db, project_id, "C2", "report_intake", user_id=author_id, plan=PROMPT_VERSIONS["decompose"] if by_llm else None)
    rep = m.Report(project_id=project_id, author_id=author_id, period=period, content=content,
                   submitted_at=submitted_at or now())
    db.add(rep)
    db.flush()
    run.generated("report", rep.id, bundle="declared")
    relate(db, project_id, "wasAttributedTo", "report", rep.id, "agent", agent_for_user(db, author_id).id, bundle="declared")
    for pos, c in enumerate(claims, 1):
        cl = m.Claim(report_id=rep.id, text=c["text"], position=pos)
        db.add(cl)
        db.flush()
        for a in c.get("atomic", []):
            ac = m.AtomicClaim(project_id=project_id, claim_id=cl.id, text=a["text"], claim_type=a.get("claim_type", "progress"),
                               reported_progress=a.get("reported_progress"))
            db.add(ac)
            db.flush()
            relate(db, project_id, "wasDerivedFrom", "atomic_claim", ac.id, "report", rep.id, bundle="declared")
            tgt = _resolve_target(db, project_id, a.get("target_code"))
            if tgt:  # sinh viên đã xem lại nên reports_on ở trạng thái CONFIRMED (Intake §4.4)
                if a.get("explicit_code"):
                    how = {"method": "RULE", "rule_code": "ID", "confidence": 1.0, "rationale": "Mã đối tượng nêu trong nhận định"}
                elif a.get("manual"):  # SV tự nhập nhận định hoặc tự chọn mục kế hoạch
                    how = {"method": "MANUAL", "confidence": 0.9, "rationale": "Sinh viên tự gắn"}
                else:
                    how = {"method": "LLM", "confidence": 0.8, "rationale": "Gắn theo nội dung, sinh viên đã xem lại",
                           "prompt_version": PROMPT_VERSIONS["decompose"]}
                create_link(db, run, project_id, "reports_on", ("atomic_claim", ac.id), tgt, status="CONFIRMED",
                            confirmed_by=author_id, **how)
    run.finish("ReportSubmitted", {"report_id": rep.id, "claims": len(claims)}, occurred_at=rep.submitted_at)
    return rep
