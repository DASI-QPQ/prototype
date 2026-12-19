"""C8 – State Analyzer (D4 Chương 5).

Hai bước xác định, nối tiếp State Builder (C7):
  compare_perspectives  State -> sai lệch của từng cặp góc nhìn (ES-RS, ES-OS, RS-OS)
  analyze_signals       State, sai lệch, bằng chứng, thời gian -> tín hiệu của từng đối tượng, chưa gắn cờ rủi ro
Thêm `coverage`: công việc và tiêu chí chưa có sản phẩm nào được liên kết (LLR-04.5).
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from .. import models as m
from ..config import settings
from ..core import now
from .provenance import Run, relate
from .state_builder import state_table
from .state_rules import RULE_VERSION, discrepancies


def evidence_rows(db: Session, project_id: int, targets: list[tuple[str, int]], include_closed=False):
    if not targets:
        return []
    conds = [and_(m.TraceLink.target_type == tt, m.TraceLink.target_id == ti) for tt, ti in targets]
    q = (select(m.TraceLink, m.Evidence, m.ArtifactVersion, m.Artifact)
         .join(m.Evidence, and_(m.TraceLink.source_type == "evidence", m.TraceLink.source_id == m.Evidence.id))
         .join(m.ArtifactVersion, m.ArtifactVersion.id == m.Evidence.artifact_version_id)
         .join(m.Artifact, m.Artifact.id == m.Evidence.artifact_id)
         .where(m.TraceLink.project_id == project_id, or_(*conds), m.TraceLink.status != "REJECTED"))
    if not include_closed:
        q = q.where(m.TraceLink.closed_at.is_(None))
    return list(db.execute(q.order_by(m.TraceLink.id)))  # thứ tự cố định: gói căn cứ là một phần lời nhắc LLM


def descendants(plan, key) -> list[tuple]:
    out = []
    for c in plan.children(key):
        out.append(c)
        out += descendants(plan, c)
    return out


def compare_perspectives(db: Session, project_id: int, plan, st: dict, run: Run) -> dict[tuple, m.Discrepancy]:
    """C8, bước 1: so sánh từng cặp góc nhìn (Bảng 6.2) trên các State đang mở do C7 dựng.

    Mỗi State Discrepancy giữ đúng hai State được so. So toàn bộ nhưng chỉ ghi phần khác, nên cho cùng kết quả dù C7
    tính lại tăng dần hay toàn bộ. Sai lệch có hiệu lực cùng lúc với State, không phải lúc C8 chạy.
    -> {(loại, id, cặp): sai lệch đang mở}"""
    t = db.get(m.Project, project_id).last_computed_at
    persp = {key: {p: st[(key[0], key[1], p)] for p in ("ES", "RS", "OS")} for key in plan.keys()
             if all((key[0], key[1], p) in st for p in ("ES", "RS", "OS"))}
    open_d = {(d.object_type, d.object_id, d.pair): d for d in
              db.scalars(select(m.Discrepancy).where(m.Discrepancy.project_id == project_id, m.Discrepancy.valid_to.is_(None)))}
    out, opened, closed = {}, [], []
    for (key, pair), result in discrepancies(persp).items():
        sa, sb = (persp[key][p] for p in pair.split("-"))
        dk = (key[0], key[1], pair)
        old = open_d.pop(dk, None)
        if old and (old.result, old.state_a_id, old.state_b_id) == (result, sa.id, sb.id):
            out[dk] = old
            continue
        if old:
            closed.append(old)
        out[dk] = m.Discrepancy(project_id=project_id, object_type=key[0], object_id=key[1], pair=pair, result=result,
                                state_a_id=sa.id, state_b_id=sb.id, valid_from=t)
        opened.append(out[dk])
    closed += open_d.values()  # đối tượng bị bỏ khỏi kế hoạch
    for d in closed:
        d.valid_to = t
        relate(db, project_id, "wasInvalidatedBy", "discrepancy", d.id, "activity", run.id)
    db.add_all(opened)
    db.flush()  # phiên đặt autoflush=False; cần id để ghi nguồn gốc
    for d in opened:
        run.generated("discrepancy", d.id)
    for sid in sorted({i for d in opened for i in (d.state_a_id, d.state_b_id)}):
        run.used("state", sid)
    return out


def analyze_signals(db: Session, project_id: int, plan, st: dict, dis: dict, t) -> dict[tuple, dict]:
    """C8, bước 2: tín hiệu của từng đối tượng (trừ tiêu chí), chưa gắn risk_flag.

    -> {đối tượng: {"sig": tín hiệu, "ev": các dòng bằng chứng, "extra": số đếm cấp đề tài}}"""
    period = timedelta(days=settings.period_days)

    # tín hiệu cấp đề tài (MR14)
    commits = db.scalar(select(func.count(m.ArtifactVersion.id)).join(m.Artifact, m.Artifact.id == m.ArtifactVersion.artifact_id)
                        .where(m.Artifact.project_id == project_id, m.Artifact.type == "commit",
                               m.ArtifactVersion.occurred_at > t - period, m.ArtifactVersion.occurred_at <= t)) or 0
    completions = db.scalar(select(func.count(m.State.id)).where(
        m.State.project_id == project_id, m.State.perspective == "OS", m.State.object_type == "criterion",
        m.State.progress == "COMPLETED", m.State.valid_from > t - period)) or 0

    out: dict[tuple, dict] = {}
    for key in plan.keys():
        if key[0] == "criterion" or (key[0], key[1], "OS") not in st:
            continue
        S = lambda p: st[(key[0], key[1], p)]
        sig = {"es": S("ES").progress, "rs": S("RS").progress, "os": S("OS").progress, "ver": S("OS").verification,
               "reason": S("OS").verification_reason}
        for pair in ("ES-RS", "ES-OS", "RS-OS"):
            d = dis.get((key[0], key[1], pair))
            sig[pair.lower().replace("-", "_")] = d.result if d else None
        sig["overdue"] = False
        if key[0] in ("task", "milestone"):
            start, due, _ = plan.dates(key)
            sig["overdue"] = t > due
        desc = descendants(plan, key)
        crit_keys = [k for k in desc if k[0] == "criterion"] + ([key] if key[0] == "criterion" else [])
        ev_rows = evidence_rows(db, project_id, crit_keys + ([key] if key[0] == "task" else []))
        # chỉ liên kết đã xác nhận: đề xuất chưa duyệt (có thể do LLM đề xuất sai) không được tự làm phát sinh cảnh báo
        sig["recheck"] = any(lk.needs_recheck and lk.status == "CONFIRMED" for lk, *_ in ev_rows)
        sig["stale_work"] = False
        if key[0] == "task" and sig["es"] == "IN_PROGRESS" and sig["os"] != "COMPLETED":
            start, _, _ = plan.dates(key)
            last = max([av.occurred_at for lk, _, av, _ in ev_rows if lk.status == "CONFIRMED" and av.occurred_at <= t],
                       default=None)
            ref = last or start
            sig["stale_work"] = (t - ref) > timedelta(days=settings.stale_days)
        sig["due_soon_open"] = False
        if key[0] == "milestone":
            _, due, _ = plan.dates(key)
            if t < due <= t + timedelta(days=settings.due_soon_days):
                sig["due_soon_open"] = any(st[(c[0], c[1], "OS")].progress != "COMPLETED"
                                           for c in plan.children(key) if c[0] == "task" and (c[0], c[1], "OS") in st)
        sig["activity_spike"] = key[0] == "project" and commits >= settings.activity_spike_commits and completions == 0
        sig["blocked_dep"] = False
        if key[0] == "task":
            task = plan.get(key)
            ms = next((x for x in plan.milestones if x["id"] == task.get("milestone_id")), None)
            by_code = {x["code"]: x for x in plan.tasks}
            if ms and t > ms["due"]:
                for dc in task.get("depends_on") or []:
                    dep = by_code.get(dc)
                    if dep and st.get(("task", dep["id"], "OS")) and st[("task", dep["id"], "OS")].progress != "COMPLETED":
                        sig["blocked_dep"] = True
        out[key] = {"sig": sig, "ev": ev_rows, "extra": {"commits": commits, "completions": completions}}
    return out


def analyze(db: Session, project_id: int, plan, st: dict, t) -> tuple[Run, dict, dict]:
    """Chạy C8 trên State hiện hành. -> (lần chạy, sai lệch đang mở, tín hiệu của từng đối tượng)"""
    run = Run(db, project_id, "C8", "analyze_states", plan=RULE_VERSION)
    dis = compare_perspectives(db, project_id, plan, st, run)
    signals = analyze_signals(db, project_id, plan, st, dis, t)
    run.finish(objects=len(signals), discrepancies=len(dis))
    return run, dis, signals

# ------------------------------------------------------------------ độ phủ sản phẩm (LLR-04.5)
# Một công việc “có sản phẩm” khi có ít nhất một liên kết CONFIRMED từ bằng chứng tới chính nó hoặc tới một tiêu chí
# của nó. Tính theo trục “như đã biết lúc t”: chỉ tính liên kết đã xác nhận trước t và chưa bị đóng tại t.
EVIDENCE_LINKS = ("satisfies", "violates", "relates_to")


def _covered(db: Session, project_id: int, t: datetime) -> dict[tuple[str, int], int]:
    q = (select(m.TraceLink.target_type, m.TraceLink.target_id, m.Evidence.artifact_id)
         .join(m.Evidence, and_(m.TraceLink.source_type == "evidence", m.TraceLink.source_id == m.Evidence.id))
         .join(m.ArtifactVersion, m.ArtifactVersion.id == m.Evidence.artifact_version_id)
         .where(m.TraceLink.project_id == project_id, m.TraceLink.status == "CONFIRMED",
                m.TraceLink.link_type.in_(EVIDENCE_LINKS),
                m.TraceLink.confirmed_at <= t, or_(m.TraceLink.closed_at.is_(None), m.TraceLink.closed_at > t),
                m.ArtifactVersion.occurred_at <= t))
    arts: dict[tuple[str, int], set[int]] = {}
    for ttype, tid, aid in db.execute(q):
        arts.setdefault((ttype, tid), set()).add(aid)
    return {k: len(v) for k, v in arts.items()}


def coverage(db: Session, project_id: int, t: datetime | None = None) -> dict:
    t = t or now()
    rows = state_table(db, project_id, t)["rows"]
    cov = _covered(db, project_id, t)
    crit_rows = [r for r in rows if r["type"] == "criterion"]
    task_rows = [r for r in rows if r["type"] == "task"]
    crit_of: dict[int, list[dict]] = {}
    for r in crit_rows:
        if r["parent"] and r["parent"][0] == "task":
            crit_of.setdefault(r["parent"][1], []).append(r)

    def view(r: dict, n: int) -> dict:
        es = r["ES"]["progress"] if r["ES"] else None
        due = datetime.fromisoformat(r["due"]) if r.get("due") else None
        return {"type": r["type"], "id": r["id"], "code": r["code"], "label": r["label"], "due": r.get("due"),
                "ES": es, "OS": r["OS"]["progress"] if r["OS"] else None, "artifacts": n,
                # theo kế hoạch đáng lẽ đã bắt đầu/hoàn thành mà chưa có sản phẩm nào: cần chú ý
                "expected": es in ("IN_PROGRESS", "COMPLETED"), "overdue": bool(due and due <= t)}

    tasks = []
    for r in task_rows:
        n = cov.get(("task", r["id"]), 0) + sum(cov.get(("criterion", c["id"]), 0) for c in crit_of.get(r["id"], []))
        tasks.append(view(r, n))
    crits = [view(r, cov.get(("criterion", r["id"]), 0)) for r in crit_rows]
    no_task = [x for x in tasks if x["artifacts"] == 0]
    no_crit = [x for x in crits if x["artifacts"] == 0]
    return {
        "t": t.isoformat(),
        "tasks_without_artifacts": no_task,
        "criteria_without_artifacts": no_crit,
        "summary": {"tasks": len(tasks), "tasks_without": len(no_task),
                    "tasks_expected_without": sum(x["expected"] for x in no_task),
                    "criteria": len(crits), "criteria_without": len(no_crit)},
    }
