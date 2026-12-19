"""API truy vết (C12): đồ thị nguồn gốc, chuỗi căn cứ của phát hiện, phân tích ảnh hưởng, nhật ký sự kiện, PROV-JSON.

Chuỗi truy vết của một phát hiện (D4 §6.3): SignalRecord -> quy tắc + phiên bản -> State Discrepancy -> State
(ES/RS/OS, quy tắc trạng thái) -> Verification Result / Trace Link -> Evidence -> phiên bản Artifact -> Activity -> Agent.
"""
from __future__ import annotations

from collections import deque

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from .. import models as m
from ..db import get_db
from .common import get_project, link_view, obj_info, to_dict

router = APIRouter(prefix="/api")

SKIP_OUT = {"activity": {"used"}}  # một lần chạy dùng rất nhiều đối tượng; không mở rộng theo hướng này khi dò chuỗi


def _key(t, i) -> str:
    return f"{t}:{i}"


def _out_edges(db: Session, t: str, i) -> list[tuple[str, str, object]]:
    """Cạnh đi ra (theo chiều dẫn xuất) từ một nút: (quan hệ, kiểu đích, id đích)."""
    out: list[tuple[str, str, object]] = []
    if t == "rule":
        return out
    if t == "signal_record":
        f = db.get(m.SignalRecord, i)
        if f:
            out.append(("appliedRule", "rule", f"{f.risk_flag}@{f.rule_version}"))
            for d in db.scalars(select(m.Decision).where(m.Decision.signal_record_id == i)):
                out.append(("hasDecision", "decision", d.id))
    elif t == "state":
        s = db.get(m.State, i)
        if s:
            inp = s.inputs or {}
            out.append(("aboutObject", s.object_type, s.object_id))
            for a in inp.get("atomic_claims", []):
                out.append(("usedClaim", "atomic_claim", a))
            for v in inp.get("support_verifications", []):
                out.append(("usedSupportingResult", "verification_result", v))
            for v in inp.get("refute_verifications", []):
                out.append(("usedRefutingResult", "verification_result", v))
            for lk in inp.get("support_links", []):
                out.append(("usedSupportingLink", "trace_link", lk))
            for lk in inp.get("refute_links", []):
                out.append(("usedRefutingLink", "trace_link", lk))
            for lk in inp.get("relates_to", []):
                out.append(("usedRelatedLink", "trace_link", lk))
            for ct, ci in inp.get("children", []):  # State của cấp dưới có hiệu lực khi State này được tạo
                cs = db.scalar(select(m.State).where(m.State.project_id == s.project_id, m.State.object_type == ct,
                                                     m.State.object_id == ci, m.State.perspective == s.perspective,
                                                     m.State.valid_from <= s.valid_from,
                                                     or_(m.State.valid_to.is_(None), m.State.valid_to > s.valid_from))
                               .order_by(m.State.valid_from.desc()).limit(1))
                if cs:
                    out.append(("aggregates", "state", cs.id))
    elif t == "discrepancy":
        d = db.get(m.Discrepancy, i)
        if d:
            out += [("compares", "state", d.state_a_id), ("compares", "state", d.state_b_id)]
    elif t == "verification_result":
        v = db.get(m.VerificationResult, i)
        if v:
            out.append(("verifies", "atomic_claim", v.atomic_claim_id))
            out += [("supportedBy", "evidence", e) for e in v.supporting_evidence]
            out += [("refutedBy", "evidence", e) for e in v.refuting_evidence]
            if v.activity_id:
                out.append(("wasGeneratedBy", "activity", v.activity_id))
    elif t == "atomic_claim":
        for lk in db.scalars(select(m.TraceLink).where(m.TraceLink.source_type == "atomic_claim", m.TraceLink.source_id == i,
                                                       m.TraceLink.link_type == "reports_on")):
            out.append(("reportsOn", lk.target_type, lk.target_id))
    elif t == "trace_link":
        lk = db.get(m.TraceLink, i)
        if lk:
            out.append(("source", lk.source_type, lk.source_id))
            out.append(("target", lk.target_type, lk.target_id))
    elif t == "activity":
        a = db.get(m.ProvActivity, i)
        if a:
            out.append(("wasAssociatedWith", "agent", a.agent_id))
            if a.on_behalf_of:
                out.append(("actedOnBehalfOf", "agent", a.on_behalf_of))
    seen = {(r, tt, ii) for r, tt, ii in out}
    if not isinstance(i, int):
        return out
    for r in db.scalars(select(m.ProvRelation).where(m.ProvRelation.subject_type == t, m.ProvRelation.subject_id == i)):
        if r.relation in SKIP_OUT.get(t, set()):
            continue
        e = (r.relation, r.object_type, r.object_id)
        if e not in seen:
            seen.add(e)
            out.append(e)
    return out


def _node(db: Session, t: str, i) -> dict:
    if t == "rule":
        code, ver = str(i).split("@")
        return {"key": _key(t, i), "type": "rule", "id": i, "code": code, "label": f"Quy tắc {code} ({ver})"}
    info = obj_info(db, t, i)
    return {"key": _key(t, i), **info}


def _graph(db: Session, roots: list[tuple[str, object]], max_depth: int, max_nodes: int = 160) -> dict:
    nodes, edges = {}, []
    q = deque((t, i, 0) for t, i in roots)
    for t, i in roots:
        nodes[_key(t, i)] = {**_node(db, t, i), "depth": 0}
    while q:
        t, i, d = q.popleft()
        if d >= max_depth:
            continue
        for rel, tt, ii in _out_edges(db, t, i):
            k = _key(tt, ii)
            edges.append({"from": _key(t, i), "to": k, "relation": rel})
            if k not in nodes:
                if len(nodes) >= max_nodes:
                    continue
                nodes[k] = {**_node(db, tt, ii), "depth": d + 1}
                q.append((tt, ii, d + 1))
    keys = set(nodes)
    return {"nodes": list(nodes.values()), "edges": [e for e in edges if e["to"] in keys]}


@router.get("/signals/{sid}/trace")
def signal_trace(sid: int, depth: int = 7, db: Session = Depends(get_db)):
    f = db.get(m.SignalRecord, sid)
    if not f:
        raise HTTPException(404)
    g = _graph(db, [("signal_record", sid)], depth)
    return {"signal": to_dict(f, exclude=("package",)), **g}


@router.get("/trace/{otype}/{oid}")
def neighborhood(otype: str, oid: int, db: Session = Depends(get_db)):
    """Lân cận một nút: cạnh đi ra (dẫn xuất từ) và cạnh đi vào (được dùng bởi)."""
    center = _node(db, otype, oid)
    out = [{"relation": r, "node": _node(db, t, i)} for r, t, i in _out_edges(db, otype, oid)]
    inc = []
    for r in db.scalars(select(m.ProvRelation).where(m.ProvRelation.object_type == otype, m.ProvRelation.object_id == oid)
                        .order_by(m.ProvRelation.id.desc()).limit(80)):
        inc.append({"relation": r.relation, "bundle": r.bundle, "node": _node(db, r.subject_type, r.subject_id)})
    if otype in ("task", "criterion", "milestone", "goal", "atomic_claim"):
        for lk in db.scalars(select(m.TraceLink).where(m.TraceLink.target_type == otype, m.TraceLink.target_id == oid)
                             .order_by(m.TraceLink.id.desc()).limit(80)):
            inc.append({"relation": f"target_of:{lk.link_type}", "bundle": lk.status, "node": _node(db, "trace_link", lk.id)})
    detail = None
    if otype == "trace_link":
        lk = db.get(m.TraceLink, oid)
        detail = link_view(db, lk) if lk else None
    elif otype == "activity":
        a = db.get(m.ProvActivity, oid)
        detail = to_dict(a) if a else None
    elif otype == "evidence":
        e = db.get(m.Evidence, oid)
        detail = to_dict(e) if e else None
    elif otype == "verification_result":
        v = db.get(m.VerificationResult, oid)
        detail = to_dict(v) if v else None
    elif otype == "state":
        s = db.get(m.State, oid)
        detail = to_dict(s) if s else None
    elif otype == "artifact_version":
        v = db.get(m.ArtifactVersion, oid)
        detail = to_dict(v, exclude=("content",)) if v else None
    return {"node": center, "out": out, "in": inc, "detail": detail}


@router.get("/projects/{pid}/impact/artifact/{aid}")
def impact(pid: int, aid: int, db: Session = Depends(get_db)):
    """Phân tích ảnh hưởng: Artifact -> Evidence -> Trace Link -> đối tượng -> State hiện hành -> phát hiện."""
    a = db.get(m.Artifact, aid)
    if not a or a.project_id != pid:
        raise HTTPException(404)
    lks = list(db.scalars(select(m.TraceLink).join(m.Evidence, and_(m.TraceLink.source_type == "evidence",
                                                                     m.TraceLink.source_id == m.Evidence.id))
                          .where(m.Evidence.artifact_id == aid, m.TraceLink.closed_at.is_(None),
                                 m.TraceLink.status != "REJECTED")))
    targets = {(lk.target_type, lk.target_id) for lk in lks}
    # mở rộng lên cấp trên theo kế hoạch hiện hành
    from ..components.state_builder import plan_at
    plan, _ = plan_at(db, pid)
    frontier = list(targets)
    while frontier:
        k = frontier.pop()
        if k[0] == "atomic_claim":
            continue
        try:
            for p in plan.parents(k):
                if p not in targets:
                    targets.add(p)
                    frontier.append(p)
        except StopIteration:
            pass
    objs = []
    for t, i in sorted(targets):
        sts = {s.perspective: {"id": s.id, "progress": s.progress, "verification": s.verification}
               for s in db.scalars(select(m.State).where(m.State.project_id == pid, m.State.object_type == t,
                                                         m.State.object_id == i, m.State.valid_to.is_(None)))}
        fs = [{"id": f.id, "risk_flag": f.risk_flag, "title": f.title, "severity": f.severity}
              for f in db.scalars(select(m.SignalRecord).where(m.SignalRecord.project_id == pid, m.SignalRecord.object_type == t,
                                                          m.SignalRecord.object_id == i, m.SignalRecord.resolved_at.is_(None)))]
        objs.append({**obj_info(db, t, i), "states": sts, "signals": fs})
    return {"artifact": to_dict(a), "links": [link_view(db, lk, with_evidence=False) for lk in lks], "objects": objs}


@router.get("/projects/{pid}/events")
def events(pid: int, type: str | None = None, limit: int = 300, db: Session = Depends(get_db)):
    q = select(m.Event).where(m.Event.project_id == pid)
    if type:
        q = q.where(m.Event.type.in_(type.split(",")))
    out = []
    for e in db.scalars(q.order_by(m.Event.recorded_at.desc(), m.Event.id.desc()).limit(limit)):
        d = to_dict(e)
        if e.activity_id:
            a = db.get(m.ProvActivity, e.activity_id)
            if a:
                ag = db.get(m.ProvAgent, a.agent_id)
                d["activity"] = {"id": a.id, "type": a.type, "component": a.component, "plan": a.plan,
                                 "agent": ag.name if ag else None}
        out.append(d)
    return out


@router.get("/projects/{pid}/prov")
def prov_json(pid: int, db: Session = Depends(get_db)):
    """Xuất PROV-JSON (W3C) của đề tài; bundle declared/observed/reviewed ghi ở thuộc tính egrs:bundle."""
    get_project(db, pid)
    doc = {"prefix": {"egrs": "https://egrs.local/ns#", "prov": "http://www.w3.org/ns/prov#"},
           "entity": {}, "activity": {}, "agent": {}}
    acts = {a.id: a for a in db.scalars(select(m.ProvActivity).where(m.ProvActivity.project_id == pid))}
    agent_ids = set()
    for a in acts.values():
        doc["activity"][f"egrs:activity/{a.id}"] = {
            "prov:type": a.type, "egrs:component": a.component, "prov:startTime": a.started_at.isoformat(),
            "prov:endTime": a.ended_at.isoformat() if a.ended_at else None, "egrs:plan": a.plan}
        doc.setdefault("wasAssociatedWith", {})[f"_:assoc{a.id}"] = {
            "prov:activity": f"egrs:activity/{a.id}", "prov:agent": f"egrs:agent/{a.agent_id}",
            **({"prov:plan": f"egrs:plan/{a.plan}"} if a.plan else {})}
        agent_ids.add(a.agent_id)
        if a.on_behalf_of:
            doc.setdefault("actedOnBehalfOf", {})[f"_:dlg{a.id}"] = {
                "prov:delegate": f"egrs:agent/{a.agent_id}", "prov:responsible": f"egrs:agent/{a.on_behalf_of}",
                "prov:activity": f"egrs:activity/{a.id}"}
            agent_ids.add(a.on_behalf_of)
    ref = lambda t, i: f"egrs:{t}/{i}"
    role = {"wasGeneratedBy": ("prov:entity", "prov:activity"), "used": ("prov:activity", "prov:entity"),
            "wasDerivedFrom": ("prov:generatedEntity", "prov:usedEntity"),
            "wasAttributedTo": ("prov:entity", "prov:agent"), "specializationOf": ("prov:specificEntity", "prov:generalEntity"),
            "wasRevisionOf": ("prov:generatedEntity", "prov:usedEntity"), "wasInvalidatedBy": ("prov:entity", "prov:activity"),
            "wasInformedBy": ("prov:informed", "prov:informant"), "hadMember": ("prov:collection", "prov:entity")}
    for r in db.scalars(select(m.ProvRelation).where(m.ProvRelation.project_id == pid)):
        a_role, b_role = role.get(r.relation, ("prov:subject", "prov:object"))
        rel = "wasDerivedFrom" if r.relation == "wasRevisionOf" else r.relation
        entry = {a_role: ref(r.subject_type, r.subject_id), b_role: ref(r.object_type, r.object_id), "egrs:bundle": r.bundle}
        if r.relation == "wasRevisionOf":
            entry["prov:type"] = "prov:Revision"
        doc.setdefault(rel, {})[f"_:r{r.id}"] = entry
        for t, i in ((r.subject_type, r.subject_id), (r.object_type, r.object_id)):
            if t == "agent":
                agent_ids.add(i)
            elif t != "activity":
                doc["entity"].setdefault(ref(t, i), {"prov:type": f"egrs:{t}"})
    for ag in db.scalars(select(m.ProvAgent).where(m.ProvAgent.id.in_(agent_ids or {-1}))):
        doc["agent"][f"egrs:agent/{ag.id}"] = {"prov:type": {"person": "prov:Person", "software": "prov:SoftwareAgent",
                                                             "llm": "prov:SoftwareAgent"}[ag.kind], "prov:label": ag.name}
    return doc
