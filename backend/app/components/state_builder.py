"""C7 – State Builder (ES, RS, OS Builder): nạp đầu vào từ CSDL, áp dụng quy tắc (state_rules), lưu State theo kiểu chỉ ghi thêm.

- Mỗi thay đổi đóng State cũ (validTo) và mở State mới; State cũ không bị sửa (SE4). Ngoại lệ: trường review.
- Tính lại từ đầu vào, không cộng dồn từ giá trị cũ => xử lý tăng dần trùng với tính lại toàn bộ (§4.3).
  Sau một sự kiện chỉ đối tượng có đầu vào đổi được tính lại, rồi lan lên cấp trên khi chữ ký trạng thái đổi
  (recompute_affected); đổi kế hoạch và đến mốc thời gian thì tính lại toàn bộ (recompute). Chỉ ghi các cặp
  ⟨đối tượng, góc nhìn⟩ có giá trị đổi.
- State Snapshot bất biến; "như đã biết lúc t" = State có khoảng hiệu lực chứa t; "trạng thái tại t" = tính lại
  từ đầu vào có thời điểm sự việc ≤ t, trình như bản xem tạm, không ghi vào State Store (§5.3).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import and_, event, or_, select, tuple_
from sqlalchemy.orm import Session

from .. import models as m
from ..core import now
from .provenance import Run, relate
from .state_rules import (
    PAIRS, RULE_VERSION, SV, ClaimFact, LinkFact, PlanView, VerifFact, compute_key, compute_states, index_facts,
)

OBJ_MODEL = {"project": m.Project, "goal": m.Goal, "milestone": m.Milestone, "task": m.Task, "criterion": m.Criterion}


def plan_at(db: Session, project_id: int, t: datetime | None = None) -> tuple[PlanView, m.PlanVersion | None]:
    q = select(m.PlanVersion).where(m.PlanVersion.project_id == project_id, m.PlanVersion.status.in_(("APPROVED", "SUPERSEDED")))
    if t:
        q = q.where(m.PlanVersion.effective_from <= t)
    pv = db.scalar(q.order_by(m.PlanVersion.version_no.desc()).limit(1))
    if not pv:
        pv = db.scalar(select(m.PlanVersion).where(m.PlanVersion.project_id == project_id,
                                                   m.PlanVersion.status.in_(("APPROVED", "SUPERSEDED")))
                       .order_by(m.PlanVersion.version_no).limit(1))
    if not pv:
        p = db.get(m.Project, project_id)
        return PlanView.from_json({"project": {"id": p.id, "title": p.title, "start": p.start_date.isoformat(),
                                               "end": p.end_date.isoformat()}}), None
    return PlanView.from_json(pv.plan, pv.version_no), pv


def load_facts(db: Session, project_id: int, t: datetime | None = None, by_occurrence: bool = False,
               targets: set[tuple] | None = None):
    """Đầu vào của C7. `targets`: chỉ nạp đầu vào nhắm tới các đối tượng này (cập nhật tăng dần)."""
    def tfilter(q):
        if targets is None:
            return q
        return q.where(tuple_(m.TraceLink.target_type, m.TraceLink.target_id).in_(list(targets) or [("none", -1)]))
    claims = []
    q = (select(m.AtomicClaim.id, m.Claim.report_id, m.Report.submitted_at, m.TraceLink.target_type,
                m.TraceLink.target_id, m.AtomicClaim.reported_progress)
         .join(m.Claim, m.Claim.id == m.AtomicClaim.claim_id).join(m.Report, m.Report.id == m.Claim.report_id)
         .join(m.TraceLink, and_(m.TraceLink.source_type == "atomic_claim", m.TraceLink.source_id == m.AtomicClaim.id))
         .where(m.AtomicClaim.project_id == project_id, m.TraceLink.link_type == "reports_on",
                m.TraceLink.status == "CONFIRMED", m.TraceLink.closed_at.is_(None)))
    for acid, rid, sub, tt, tid, prog in db.execute(tfilter(q)):
        claims.append(ClaimFact(acid, rid, sub, (tt, tid), prog))

    links = []
    q = (select(m.TraceLink, m.Evidence, m.ArtifactVersion.occurred_at)
         .join(m.Evidence, and_(m.TraceLink.source_type == "evidence", m.TraceLink.source_id == m.Evidence.id))
         .join(m.ArtifactVersion, m.ArtifactVersion.id == m.Evidence.artifact_version_id)
         .where(m.TraceLink.project_id == project_id, m.TraceLink.status == "CONFIRMED",
                m.TraceLink.link_type.in_(("satisfies", "violates", "relates_to")),
                m.TraceLink.target_type.in_(("criterion", "task"))))
    if by_occurrence and t:
        q = q.where(or_(m.TraceLink.closed_at.is_(None), m.TraceLink.closed_at > t))
    else:
        q = q.where(m.TraceLink.closed_at.is_(None), m.TraceLink.needs_recheck.is_(False), m.Evidence.stale.is_(False))
    for lk, ev, occurred in db.execute(tfilter(q)):
        if by_occurrence and t and ev.stale and ev.stale_at and ev.stale_at <= t:
            continue
        known = max(ev.captured_at, lk.confirmed_at or lk.created_at)
        links.append(LinkFact(lk.id, lk.link_type, ev.id, (lk.target_type, lk.target_id), occurred if by_occurrence else known))

    vq = select(m.VerificationResult).where(m.VerificationResult.project_id == project_id)
    if targets is not None:
        vq = vq.where(m.VerificationResult.atomic_claim_id.in_([c.atomic_claim_id for c in claims] or [-1]))
    verifs = [VerifFact(v.id, v.atomic_claim_id, v.verdict, v.reason, v.verified_at) for v in db.scalars(vq)]
    return claims, links, verifs


def _open_states(db: Session, project_id: int) -> dict[tuple, m.State]:
    rows = db.scalars(select(m.State).where(m.State.project_id == project_id, m.State.valid_to.is_(None)))
    return {(s.object_type, s.object_id, s.perspective): s for s in rows}


def recompute(db: Session, project_id: int, cause: str = "manual") -> dict:
    """Tính lại toàn bộ đồ thị (đổi kế hoạch, đến mốc thời gian, hoặc khi không rõ phạm vi bị ảnh hưởng)."""
    t = now()
    plan, pv = plan_at(db, project_id, t)
    claims, links, verifs = load_facts(db, project_id)
    states = compute_states(plan, t, claims, links, verifs)
    _take_dirty(db, project_id)
    res = _persist(db, project_id, t, pv, states, cause, full=True)
    res["mode"] = "full"
    return res


# ------------------------------------------------------------------ cập nhật tăng dần (§4.3)
# Mọi thay đổi đầu vào của C7 đều đi qua ba bảng: TraceLink (reports_on, satisfies/violates/relates_to; xác nhận,
# bác bỏ, đóng, đánh dấu kiểm tra lại), VerificationResult và Evidence (trở nên cũ). Bộ nghe before_flush ghi lại
# đối tượng bị chạm cho từng đề tài, nên không chỗ ghi nào có thể quên báo cho C7.
CHECK_INCREMENTAL = False  # kiểm thử bật lên để so mỗi lần tăng dần với tính lại toàn bộ


@event.listens_for(Session, "before_flush")
def _track_dirty(session: Session, flush_context, instances) -> None:
    d = session.info.setdefault("egrs_dirty", set())
    for obj in list(session.new) + list(session.dirty) + list(session.deleted):
        if isinstance(obj, m.TraceLink):
            d.add((obj.project_id, obj.target_type, obj.target_id))
        elif isinstance(obj, m.VerificationResult):
            d.add((obj.project_id, "atomic_claim", obj.atomic_claim_id))
        elif isinstance(obj, m.Evidence) and obj not in session.new:
            d.add((obj.project_id, "evidence", obj.id))


@event.listens_for(Session, "after_rollback")
def _drop_dirty(session: Session) -> None:
    session.info.pop("egrs_dirty", None)


def _take_dirty(db: Session, project_id: int) -> set[tuple[str, int]]:
    d = db.info.get("egrs_dirty", set())
    mine = {x for x in d if x[0] == project_id}
    d -= mine
    return {(x[1], x[2]) for x in mine}


def _seed_keys(db: Session, project_id: int, touched: set[tuple[str, int]], plan: PlanView) -> set[tuple]:
    """Đổi đối tượng bị chạm thành đối tượng kế hoạch có đầu vào thay đổi."""
    keys = {k for k in touched if k[0] in ("criterion", "task", "milestone", "goal", "project")}
    acs = [i for t, i in touched if t == "atomic_claim"]
    evs = [i for t, i in touched if t == "evidence"]
    if acs:
        keys |= {(tt, ti) for tt, ti in db.execute(
            select(m.TraceLink.target_type, m.TraceLink.target_id).where(
                m.TraceLink.source_type == "atomic_claim", m.TraceLink.source_id.in_(acs), m.TraceLink.link_type == "reports_on"))}
    if evs:
        keys |= {(tt, ti) for tt, ti in db.execute(
            select(m.TraceLink.target_type, m.TraceLink.target_id).where(
                m.TraceLink.source_type == "evidence", m.TraceLink.source_id.in_(evs)))}
    known = set(plan.keys())
    keys = {k for k in keys if k in known}
    # liên kết relates_to tới Task là căn cứ "đang làm" của các tiêu chí của nó (state_rules.build_os)
    keys |= {c for k in list(keys) if k[0] == "task" for c in plan.children(k) if c[0] == "criterion"}
    return keys


def _stored_sv(cur: dict, key: tuple) -> dict[str, SV] | None:
    out = {}
    for p in ("ES", "RS", "OS"):
        s = cur.get((key[0], key[1], p))
        if s is None:
            return None
        out[p] = SV(s.progress, s.verification, s.verification_reason, s.rule, dict(s.inputs or {}), s.note)
    return out


def recompute_affected(db: Session, project_id: int, cause: str = "manual") -> dict:
    """Chỉ tính lại đối tượng có đầu vào đổi, rồi lan lên cấp trên chừng nào chữ ký trạng thái còn đổi.

    Quay về tính toàn bộ khi: chưa tính lần nào, đã qua một mốc thời gian (ES đổi theo thời gian),
    kế hoạch đổi phiên bản, hoặc có đối tượng chưa có State.
    """
    from .pipeline import needs_tick

    db.flush()
    t = now()
    proj = db.get(m.Project, project_id)
    plan, pv = plan_at(db, project_id, t)
    cur = _open_states(db, project_id)
    pv_no = pv.version_no if pv else 0
    root = cur.get(("project", project_id, "ES"))
    if not proj.last_computed_at or needs_tick(db, project_id, t) or not root or root.inputs.get("plan_version") != pv_no:
        return recompute(db, project_id, cause)
    seeds = _seed_keys(db, project_id, _take_dirty(db, project_id), plan)
    if not seeds:
        return {"changed": [], "at": t.isoformat(), "mode": "incremental", "recomputed": 0}
    # đầu vào cần nạp: đối tượng có thể phải tính lại (hạt giống và mọi cấp trên)
    need, stack = set(seeds), list(seeds)
    while stack:
        for p in plan.parents(stack.pop()):
            if p not in need:
                need.add(p)
                stack.append(p)
    claims, links, verifs = load_facts(db, project_id, targets=need)
    idx = index_facts(t, claims, links, verifs)
    done: dict = {}
    computed: dict = {}
    moved: set = set()
    for key in plan.keys():
        if key in seeds or any(c in moved for c in plan.children(key)):
            sv = compute_key(plan, key, t, idx, done)
            computed[key] = done[key] = sv
            old = _stored_sv(cur, key)
            if old is None:
                return recompute(db, project_id, cause)
            if any(old[p].signature() != sv[p].signature() for p in sv):
                moved.add(key)
        else:
            old = _stored_sv(cur, key)
            if old is None:
                return recompute(db, project_id, cause)
            done[key] = old
    res = _persist(db, project_id, t, pv, computed, cause, full=False)
    res.update(mode="incremental", recomputed=len(computed), seeds=len(seeds))
    if CHECK_INCREMENTAL:
        _assert_matches_full(db, project_id, t, plan)
    return res


def _assert_matches_full(db: Session, project_id: int, t: datetime, plan: PlanView) -> None:
    claims, links, verifs = load_facts(db, project_id)
    full = compute_states(plan, t, claims, links, verifs)
    cur = _open_states(db, project_id)
    bad = [f"{k}:{p} stored={cur[(k[0], k[1], p)].progress, cur[(k[0], k[1], p)].verification} full={sv.signature()[:2]}"
           for k, persp in full.items() for p, sv in persp.items()
           if (cur[(k[0], k[1], p)].progress, cur[(k[0], k[1], p)].verification if p == "OS" else None)
           != (sv.progress, sv.verification if p == "OS" else None)]
    if bad:
        raise AssertionError("Cập nhật tăng dần khác tính lại toàn bộ: " + "; ".join(bad[:10]))


def _persist(db: Session, project_id: int, t: datetime, pv: m.PlanVersion | None, states: dict, cause: str,
             full: bool) -> dict:
    """Ghi các cặp ⟨đối tượng, góc nhìn⟩ có giá trị đổi; `states` là toàn bộ đồ thị (full) hoặc phần được tính lại."""
    run = Run(db, project_id, "C7", "reconstruct_state", plan=RULE_VERSION,
              attrs={"cause": cause, "mode": "full" if full else "incremental", "objects": len(states)})
    cur = _open_states(db, project_id)
    changed = []
    live = set()
    for key, persp in states.items():
        for p, sv in persp.items():
            k = (key[0], key[1], p)
            live.add(k)
            old = cur.get(k)
            new_inputs = {**sv.inputs, "plan_version": pv.version_no if pv else 0}
            if old and (old.progress, old.verification, old.verification_reason) == sv.signature() \
                    and old.rule == sv.rule and old.inputs == new_inputs:
                continue
            if old:
                old.valid_to = t
                relate(db, project_id, "wasInvalidatedBy", "state", old.id, "activity", run.id)
            st = m.State(project_id=project_id, object_type=key[0], object_id=key[1], perspective=p,
                         progress=sv.progress, verification=sv.verification if p == "OS" else None,
                         verification_reason=sv.reason if p == "OS" else None,
                         review="PENDING" if p == "OS" else None, valid_from=t, rule=sv.rule,
                         inputs=new_inputs, note=sv.note,
                         rule_version=RULE_VERSION)
            db.add(st)
            db.flush()
            cur[k] = st
            run.generated("state", st.id)
            changed.append({"object": [key[0], key[1]], "perspective": p, "from": old.progress if old else None,
                            "to": sv.progress, "verification": sv.verification, "rule": sv.rule, "state_id": st.id})
    if full:
        for k, old in list(cur.items()):  # đối tượng bị bỏ khỏi kế hoạch
            if k not in live and old.valid_to is None:
                old.valid_to = t
    proj = db.get(m.Project, project_id)
    proj.last_computed_at = t
    ev = run.finish("StateChanged" if changed else None, {"changes": changed[:200], "count": len(changed), "cause": cause})
    if ev:
        for s in changed:
            st = db.get(m.State, s["state_id"])
            st.event_id = ev.id
    db.flush()
    return {"changed": changed, "at": t.isoformat()}


def take_snapshot(db: Session, project_id: int, trigger: str, note: str = "") -> m.StateSnapshot:
    """Ảnh chụp giữ cả State và State Discrepancy đang mở, nên phải gọi sau khi C8 đã so sánh cặp (pipeline.monitor)."""
    t = now()
    _, pv = plan_at(db, project_id, t)
    sids = [s.id for s in db.scalars(select(m.State).where(m.State.project_id == project_id, m.State.valid_to.is_(None)))]
    dids = [d.id for d in db.scalars(select(m.Discrepancy).where(m.Discrepancy.project_id == project_id,
                                                                  m.Discrepancy.valid_to.is_(None)))]
    snap = m.StateSnapshot(project_id=project_id, taken_at=t, trigger=trigger, plan_version_id=pv.id if pv else None,
                           rule_version=RULE_VERSION, state_ids=sids, discrepancy_ids=dids, note=note)
    db.add(snap)
    db.flush()
    run = Run(db, project_id, "C7", "take_snapshot", plan=RULE_VERSION)
    run.generated("state_snapshot", snap.id)
    for sid in sids:
        relate(db, project_id, "hadMember", "state_snapshot", snap.id, "state", sid)
    run.finish("SnapshotTaken", {"snapshot_id": snap.id, "trigger": trigger})
    return snap


# ------------------------------------------------------------------ truy vấn / trình bày
def _states_valid_at(db: Session, project_id: int, t: datetime | None):
    q = select(m.State).where(m.State.project_id == project_id)
    if t is None:
        q = q.where(m.State.valid_to.is_(None))
    else:
        q = q.where(m.State.valid_from <= t, or_(m.State.valid_to.is_(None), m.State.valid_to > t))
    return list(db.scalars(q))


def _discs_valid_at(db: Session, project_id: int, t: datetime | None):
    q = select(m.Discrepancy).where(m.Discrepancy.project_id == project_id)
    if t is None:
        q = q.where(m.Discrepancy.valid_to.is_(None))
    else:
        q = q.where(m.Discrepancy.valid_from <= t, or_(m.Discrepancy.valid_to.is_(None), m.Discrepancy.valid_to > t))
    return list(db.scalars(q))


def _ordered(plan: PlanView) -> list[tuple[tuple, int, tuple | None]]:
    """Thứ tự hiển thị cây: Project > Goal > Milestone > Task > Criterion. -> [(key, depth, parent)]"""
    out, seen = [], set()

    def add(key, depth, parent):
        out.append((key, depth, parent))
        seen.add(key)

    P = ("project", plan.project["id"])
    add(P, 0, None)
    for g in plan.goals:
        gk = ("goal", g["id"])
        add(gk, 1, P)
        for mk in plan.children(gk):
            if mk in seen:
                continue
            add(mk, 2, gk)
            for ck in plan.children(mk):
                if ck in seen:
                    continue
                add(ck, 3, mk)
                for cc in plan.children(ck):
                    add(cc, 4, ck)
    for key in plan.keys():
        if key not in seen:
            add(key, 2 if key[0] == "milestone" else 3 if key[0] == "task" else 4, None)
            for cc in plan.children(key) if key[0] == "task" else []:
                if cc not in seen:
                    add(cc, 4, key)
    return out


def state_table(db: Session, project_id: int, t: datetime | None = None, states_override: dict | None = None) -> dict:
    plan, pv = plan_at(db, project_id, t)
    rows = []
    if states_override is None:
        st = {(s.object_type, s.object_id, s.perspective): s for s in _states_valid_at(db, project_id, t)}
        dis = {(d.object_type, d.object_id, d.pair): d.result for d in _discs_valid_at(db, project_id, t)}
    else:
        st, dis = {}, {}
    for key, depth, parent in _ordered(plan):
        o = plan.get(key)
        row = {"type": key[0], "id": key[1], "code": o.get("code") or "P", "label": plan.label(key), "depth": depth,
               "parent": list(parent) if parent else None}
        if key[0] in ("task", "milestone", "criterion"):
            s, d, _ = plan.dates(key)
            row["start"], row["due"] = s.isoformat(), d.isoformat()
        for p in ("ES", "RS", "OS"):
            if states_override is not None:
                sv: SV = states_override[key][p]
                row[p] = {"progress": sv.progress, "verification": sv.verification if p == "OS" else None,
                          "reason": sv.reason if p == "OS" else None, "rule": sv.rule, "note": sv.note}
            else:
                s = st.get((key[0], key[1], p))
                row[p] = None if not s else {
                    "id": s.id, "progress": s.progress, "verification": s.verification, "reason": s.verification_reason,
                    "review": s.review, "rule": s.rule, "note": s.note, "valid_from": s.valid_from.isoformat()}
        if states_override is not None:
            from .state_rules import compare
            row["discrepancies"] = {f"{a}-{b}": compare(row[a]["progress"], row[b]["progress"]) for a, b in PAIRS}
        else:
            row["discrepancies"] = {f"{a}-{b}": dis.get((key[0], key[1], f"{a}-{b}")) for a, b in PAIRS}
        rows.append(row)
    return {"plan_version": pv.version_no if pv else 0, "at": t.isoformat() if t else None, "rows": rows}


def preview_at(db: Session, project_id: int, t: datetime) -> dict:
    """"Trạng thái tại t": dùng đầu vào có thời điểm sự việc ≤ t, kể cả dữ liệu ghi nhận muộn. Không lưu."""
    plan, _ = plan_at(db, project_id, t)
    claims, links, verifs = load_facts(db, project_id, t, by_occurrence=True)
    states = compute_states(plan, t, claims, links, verifs)
    res = state_table(db, project_id, t, states_override=states)
    res["mode"] = "state_at_t (xem tạm, không lưu)"
    return res
