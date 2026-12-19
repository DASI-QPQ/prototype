"""C5 – Trace Linker (cơ chế liên kết, D4 Chương 3; tài liệu liên kết giữa các sản phẩm phần mềm).

Ba cách tạo Trace Link, áp dụng theo thứ tự: RULE (định danh/quy ước, CONFIRMED) -> LLM (PROPOSED, chờ
người xác nhận) -> MANUAL (GVHD khai báo: CONFIRMED; SV khai liên kết bằng chứng: PROPOSED, chờ GVHD). Phép kiểm
có cấu trúc của tiêu chí (Intake Bảng 2.1) tạo liên kết satisfies/violates bằng quy tắc, không cần LLM, và bỏ qua
tệp SV nộp trực tiếp. Khi Artifact có phiên bản mới: liên kết được
chuyển sang phiên bản mới nếu nội dung tại locator không đổi, ngược lại đánh dấu needsRecheck (U6/DR7).
"""
from __future__ import annotations

import fnmatch
from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import confidence_level, find_codes, now, sha256
from ..llm.base import PROMPT_VERSIONS, LLMError, get_llm
from .artifact_retriever import retrieve, scope_versions
from .locate import _ev, code_symbols, doc_paragraphs, locate_best, metric_value, parse_test_run, relocate, table_info
from .plan_report_processor import aliases as names
from .plan_report_processor.aliases import resolve_mention
from .provenance import Run, agent_for_user, emit, relate

RULE_CHECK = "SC"  # mã quy tắc cho phép kiểm có cấu trúc (LR4 trong báo cáo; khác ràng buộc SC1–SC11)
IDENTIFIER_RULES = ("LR1", "LR2", "LR3")  # chạy lại được trên phiên bản mới; MN thì không, vì chỉ đề xuất một lần
EVIDENCE_LINKS = ("supports", "refutes", "satisfies", "violates")  # liên kết làm căn cứ cho kiểm chứng và OS
DECLARABLE_LINKS = (*EVIDENCE_LINKS, "relates_to")  # kiểu người dùng khai được; reports_on chỉ do báo cáo sinh ra


# ------------------------------------------------------------------ tiện ích
def evidence_for(db: Session, run: Run | None, version: m.ArtifactVersion, loc: dict) -> m.Evidence:
    ev = db.scalar(select(m.Evidence).where(m.Evidence.artifact_version_id == version.id,
                                            m.Evidence.content_hash == loc["content_hash"],
                                            m.Evidence.granularity == loc["granularity"]))
    if ev:
        return ev
    ev = m.Evidence(project_id=version.project_id, artifact_id=version.artifact_id, artifact_version_id=version.id,
                    artifact_version=version.version, excerpt=loc["excerpt"], granularity=loc["granularity"],
                    locator=loc["locator"], content_hash=loc["content_hash"], captured_at=now())
    db.add(ev)
    db.flush()
    relate(db, version.project_id, "wasDerivedFrom", "evidence", ev.id, "artifact_version", version.id)
    if run:
        run.generated("evidence", ev.id)
    return ev


def create_link(db: Session, run: Run, project_id: int, link_type: str, source: tuple[str, int],
                target: tuple[str, int], *, status: str, method: str, rationale: str = "", confidence: float = 1.0,
                rule_code: str | None = None, confirmed_by: int | None = None,
                prompt_version: str | None = None) -> m.TraceLink:
    lk = m.TraceLink(project_id=project_id, link_type=link_type, source_type=source[0], source_id=source[1],
                     target_type=target[0], target_id=target[1], status=status, method=method, rule_code=rule_code,
                     rationale=rationale, confidence=confidence, confidence_level=confidence_level(confidence),
                     created_at=now(), created_by=run.activity.component, confirmed_by=confirmed_by,
                     confirmed_at=now() if status == "CONFIRMED" else None, prompt_version=prompt_version)
    db.add(lk)
    db.flush()
    run.generated("trace_link", lk.id, bundle="declared" if method == "MANUAL" else "observed")
    run.used(*source)
    run.used(*target)
    if confirmed_by:
        relate(db, project_id, "wasAttributedTo", "trace_link", lk.id, "agent", agent_for_user(db, confirmed_by).id,
               bundle="reviewed")
    emit(db, project_id, "LinkConfirmed" if status == "CONFIRMED" else "LinkProposed",
         {"link_id": lk.id, "type": link_type, "source": list(source), "target": list(target), "method": method},
         activity_id=run.id)
    return lk


def _open_links(db: Session, project_id: int):
    return select(m.TraceLink).where(m.TraceLink.project_id == project_id, m.TraceLink.closed_at.is_(None))


def plan_tasks(db: Session, project_id: int) -> dict[str, m.Task]:
    return {t.code: t for t in db.scalars(select(m.Task).where(m.Task.project_id == project_id))}


# ------------------------------------------------------------------ RULE: LR1–LR3
def apply_identifier_rules(db: Session, project_id: int, versions: list[m.ArtifactVersion]) -> list[m.TraceLink]:
    tasks = plan_tasks(db, project_id)
    if not versions or not tasks:
        return []
    run = Run(db, project_id, "C5", "link_by_identifier", plan="LR1-LR3")
    out = []
    for v in versions:
        if v.deleted:
            continue
        art = db.get(m.Artifact, v.artifact_id)
        hits: list[tuple[m.Task, str, str]] = []
        if art.type in ("commit", "pull_request"):
            text = f"{v.meta.get('message', '')} {v.meta.get('branch', '')}"
            hits = [(tasks[c], "LR1", f"Mã {c} xuất hiện trong thông điệp commit/tên nhánh: “{v.meta.get('message', '')[:120]}”")
                    for c in find_codes(text) if c in tasks]
        elif art.type in ("issue", "board_card"):
            hits = [(tasks[c], "LR2", f"Issue/thẻ công việc ghi mã {c}") for c in find_codes(art.title) if c in tasks]
            if not hits:  # không ghi mã: dùng bí danh đã xác nhận của công việc (hợp nhất thực thể, LLR-02.7)
                r = resolve_mention(db, project_id, art.title, types=("task",))
                b = r["best"]
                if b and b["via"] in ("alias", "code") and not r["ambiguous"] and b["code"] in tasks:
                    hits = [(tasks[b["code"]], "LR2", f"Tiêu đề issue/thẻ khớp bí danh đã xác nhận “{b['matched']}” của {b['code']}")]
        else:
            path = v.meta.get("path", "")
            for t in tasks.values():
                for pat in t.output_paths or []:
                    if path and (fnmatch.fnmatch(path, pat) or path.startswith(pat.rstrip("*"))):
                        hits.append((t, "LR3", f"Tệp {path} thuộc đầu ra khai báo của {t.code} ({pat})"))
                        break
        for task, rule, why in hits:
            loc = locate_best(art.type, art.group, v.meta.get("path", art.title), v.version, v.content, task.title, v.meta)
            ev = evidence_for(db, run, v, loc)
            exists = db.scalar(_open_links(db, project_id).where(
                m.TraceLink.source_type == "evidence", m.TraceLink.source_id == ev.id,
                m.TraceLink.target_type == "task", m.TraceLink.target_id == task.id))
            if not exists:
                out.append(create_link(db, run, project_id, "relates_to", ("evidence", ev.id), ("task", task.id),
                                       status="CONFIRMED", method="RULE", rule_code=rule, rationale=why))
    run.finish(None, links=len(out))
    return out


# ------------------------------------------------------------------ RULE: phép kiểm có cấu trúc
def _find_version(versions: list[m.ArtifactVersion], arts: dict[int, m.Artifact], path: str | None,
                  types: tuple[str, ...] = ()) -> m.ArtifactVersion | None:
    best = None
    for v in versions:
        a = arts[v.artifact_id]
        if types and a.type not in types:
            continue
        if path and not (a.uri.endswith(":" + path) or a.title == path or v.meta.get("path") == path):
            continue
        if best is None or (v.occurred_at, v.id) > (best.occurred_at, best.id):
            best = v
    return best


def evaluate_check(check: dict, versions: list[m.ArtifactVersion], arts: dict[int, m.Artifact]):
    """-> (link_type, version, loc, rationale) hoặc None khi chưa có Artifact tương ứng."""
    kind = check.get("kind")
    if kind == "test_pass":
        runs = [v for v in versions if arts[v.artifact_id].type == "test_run"]
        rel = []
        for v in sorted(runs, key=lambda v: (v.occurred_at, v.id)):
            tr = parse_test_run(v.content)
            tests = [t for t in tr.get("tests", []) if check.get("test", "") in t.get("test", "")]
            if tests:
                rel.append((v, tr, tests))
        if not rel:
            return None
        v, tr, tests = rel[-1]  # lần chạy mới nhất có chạy bộ kiểm thử này
        failed = [t for t in tests if t.get("outcome") != "passed"]
        lines = [f"run {tr.get('run_id')} @ commit {tr.get('commit')} – {tr.get('conclusion')}"] + \
                [f"{t['test']}: {t['outcome']}{' – ' + t['message'] if t.get('message') else ''}" for t in tests]
        ex = "\n".join(lines)
        loc = {"excerpt": ex, "granularity": "test_run", "content_hash": sha256(ex),
               "locator": {"run_id": tr.get("run_id"), "commit": tr.get("commit"), "tests": [t["test"] for t in tests]}}
        if failed:
            return "violates", v, loc, f"{len(failed)}/{len(tests)} ca kiểm thử của {check.get('test')} thất bại ở lần chạy {tr.get('run_id')}."
        return "satisfies", v, loc, f"Tất cả {len(tests)} ca kiểm thử của {check.get('test')} đạt ở lần chạy {tr.get('run_id')}."
    v = _find_version(versions, arts, check.get("path"))
    if not v:
        return None
    path = check.get("path")
    if kind == "symbol_exists":
        sym = next((s for s in code_symbols(v.content) if s["symbol"] == check["symbol"]), None)
        if sym:
            loc = {"excerpt": sym["text"], "granularity": "function", "content_hash": sha256(sym["text"]),
                   "locator": {"path": path, "symbol": sym["symbol"], "line_start": sym["line_start"], "line_end": sym["line_end"]}}
            return "satisfies", v, loc, f"Có định nghĩa {check['symbol']} trong {path} (dòng {sym['line_start']}–{sym['line_end']}) tại phiên bản {v.version[:10]}."
        head = "\n".join(v.content.splitlines()[:40])
        loc = {"excerpt": head, "granularity": "file", "content_hash": sha256(head), "locator": {"path": path, "line_start": 1, "line_end": 40}}
        return "violates", v, loc, f"Tệp {path} tại phiên bản {v.version[:10]} không còn định nghĩa {check['symbol']}."
    if kind == "file_exists":
        paras = doc_paragraphs(v.content)
        ex = paras[0]["text"] if paras else v.content[:400]
        loc = {"excerpt": ex, "granularity": "document", "content_hash": sha256(ex), "locator": {"path": path}}
        return "satisfies", v, loc, f"Tệp {path} tồn tại tại phiên bản {v.version[:10]}."
    if kind in ("min_rows", "metric_threshold"):
        info = table_info(v.content)
        lines = v.content.splitlines()
        ex = "\n".join(lines[:12]) + (f"\n… ({info['rows']} dòng dữ liệu)" if len(lines) > 12 else "")
        loc = {"excerpt": ex, "granularity": "table", "content_hash": sha256(ex),
               "locator": {"path": path, "rows": info["rows"], "header": info["header"]}}
        if kind == "min_rows":
            ok = info["rows"] >= check["min"]
            return ("satisfies" if ok else "violates"), v, loc, f"{path} có {info['rows']} dòng dữ liệu (yêu cầu ≥ {check['min']})."
        val = metric_value(v.content, check["metric"])
        if val is None:
            return None
        loc["locator"]["column"] = check["metric"]
        ok = val >= check["min"]
        return ("satisfies" if ok else "violates"), v, loc, f"{check['metric']} = {val} trong {path} (yêu cầu ≥ {check['min']})."
    return None


def run_structured_checks(db: Session, project_id: int, t: datetime | None = None) -> list[m.TraceLink]:
    t = t or now()
    crits = [c for c in db.scalars(select(m.Criterion).where(m.Criterion.project_id == project_id)) if c.check]
    if not crits:
        return []
    run = Run(db, project_id, "C5", "structured_check", plan="SC-v1")
    # Tệp SV nộp trực tiếp có tên và nội dung tự đặt nên không được tự sinh liên kết CONFIRMED; muốn dùng làm căn cứ
    # thì SV khai liên kết và GVHD xác nhận (LLR-04.6).
    versions = [v for v in scope_versions(db, project_id, t) if v.meta.get("uploader_role") != "supervisee"]
    arts = {a.id: a for a in db.scalars(select(m.Artifact).where(m.Artifact.project_id == project_id))}
    out = []
    for c in crits:
        res = evaluate_check(c.check, versions, arts)
        cur = list(db.scalars(_open_links(db, project_id).where(
            m.TraceLink.rule_code == RULE_CHECK, m.TraceLink.target_type == "criterion", m.TraceLink.target_id == c.id)))
        if res is None:
            for lk in cur:
                lk.closed_at = now()
            continue
        ltype, v, loc, why = res
        ev = evidence_for(db, run, v, loc)
        if any(lk.source_id == ev.id and lk.link_type == ltype for lk in cur):
            continue
        for lk in cur:  # liên kết cũ được đóng; lịch sử được giữ (P5)
            lk.closed_at = now()
            emit(db, project_id, "LinkClosed", {"link_id": lk.id, "reason": "structured check re-evaluated"}, activity_id=run.id)
        out.append(create_link(db, run, project_id, ltype, ("evidence", ev.id), ("criterion", c.id), status="CONFIRMED",
                               method="RULE", rule_code=RULE_CHECK, rationale=why, confidence=1.0))
    run.finish(None, links=len(out))
    return out


# ------------------------------------------------------------------ duy trì theo phiên bản (U6)
def recheck_links(db: Session, project_id: int, new_versions: list[m.ArtifactVersion]) -> dict:
    stats = {"carried": 0, "recheck": 0, "closed": 0}
    if not new_versions:
        return stats
    run = Run(db, project_id, "C5", "recheck_links", plan="recheck-v1")
    for v in new_versions:
        q = (_open_links(db, project_id).join(m.Evidence, and_(m.TraceLink.source_type == "evidence",
                                                               m.TraceLink.source_id == m.Evidence.id))
             .where(m.Evidence.artifact_id == v.artifact_id, m.Evidence.artifact_version_id != v.id,
                    m.TraceLink.status != "REJECTED", or_(m.TraceLink.rule_code.is_(None), m.TraceLink.rule_code != RULE_CHECK)))
        for lk in list(db.scalars(q)):
            ev = db.get(m.Evidence, lk.source_id)
            if lk.rule_code in IDENTIFIER_RULES:  # liên kết theo định danh: quy tắc chạy lại trên phiên bản mới
                lk.closed_at = now()
                stats["closed"] += 1
                continue
            new_text = None if v.deleted else relocate(ev.locator, ev.granularity, v.content)
            if new_text is not None and sha256(new_text) == ev.content_hash:
                loc = {"excerpt": new_text, "granularity": ev.granularity, "locator": ev.locator, "content_hash": ev.content_hash}
                nev = evidence_for(db, run, v, loc)
                lk.closed_at = now()
                nl = create_link(db, run, project_id, lk.link_type, ("evidence", nev.id), (lk.target_type, lk.target_id),
                                 status=lk.status, method=lk.method, rule_code=lk.rule_code,
                                 rationale=lk.rationale + " (chuyển sang phiên bản mới; nội dung tại vị trí không đổi)",
                                 confidence=lk.confidence, confirmed_by=lk.confirmed_by, prompt_version=lk.prompt_version)
                relate(db, project_id, "wasRevisionOf", "trace_link", nl.id, "trace_link", lk.id)
                stats["carried"] += 1
            elif not lk.needs_recheck:
                lk.needs_recheck = True
                ev.stale, ev.stale_at = True, now()
                emit(db, project_id, "LinkRecheckMarked",
                     {"link_id": lk.id, "evidence_id": ev.id, "new_version": v.version}, activity_id=run.id)
                stats["recheck"] += 1
    run.finish(None, **stats)
    return stats


# ------------------------------------------------------------------ RULE: biên bản họp nhắc tới mục kế hoạch (LLR-01.6)
MENTION_TYPES = ("meeting_minutes",)


def propose_from_mentions(db: Session, project_id: int, versions: list[m.ArtifactVersion]) -> list[m.TraceLink]:
    """Mỗi đoạn biên bản họp nhắc tới một mục kế hoạch bằng mã hoặc bí danh đã xác nhận -> đề xuất liên kết.

    Loại quan hệ (satisfies/violates/relates_to) do LLM phân loại trên chính đoạn đó; LLM lỗi thì vẫn đề xuất
    relates_to, vì việc đoạn văn nhắc tới mục kế hoạch là do quy tắc nhận ra. Liên kết ở trạng thái PROPOSED, cần
    người xác nhận như mọi đề xuất khác.
    """
    vs = [v for v in versions if not v.deleted and db.get(m.Artifact, v.artifact_id).type in MENTION_TYPES]
    if not vs:
        return []
    llm = get_llm()
    run = Run(db, project_id, "C5", "link_by_mention", plan="MN", attrs={"llm": llm.name})
    objs = names.plan_objects(db, project_id)
    al_rows = names.aliases(db, project_id)
    task_of = {o["id"]: o for o in objs if o["type"] == "task"}
    crit_task = {c.id: c.task_id for c in db.scalars(select(m.Criterion).where(m.Criterion.project_id == project_id))}
    out = []
    for v in vs:
        art = db.get(m.Artifact, v.artifact_id)
        path = v.meta.get("path", art.title)
        for p in doc_paragraphs(v.content or ""):
            r = resolve_mention(db, project_id, p["text"], types=("task", "criterion"), objects=objs, alias_rows=al_rows)
            b = r["best"]
            if not b or b["via"] not in ("code", "alias") or r["ambiguous"]:
                continue
            tkey = (b["type"], b["id"])
            if db.scalar(select(m.TraceLink.id).join(m.Evidence, m.TraceLink.source_id == m.Evidence.id)
                         .where(m.TraceLink.source_type == "evidence", m.Evidence.artifact_id == art.id,
                                m.TraceLink.target_type == tkey[0], m.TraceLink.target_id == tkey[1])):
                continue
            o = next(x for x in objs if (x["type"], x["id"]) == tkey)
            parent = task_of.get(crit_task.get(o["id"])) if o["type"] == "criterion" else None
            target = {"type": o["type"], "id": o["id"], "text": o["text"],
                      "context": f"{parent['code']} {parent['text']}" if parent else ""}
            loc = _ev(p["text"], "paragraph", {"path": path, "section": p["section"], "paragraph": p["paragraph"],
                                                 "char_start": p["char_start"], "char_end": p["char_end"]})
            try:
                res = llm.classify_link(target, {**loc, "title": art.title})
            except LLMError:
                res = {"decision": "relates_to", "rationale": "LLM chưa phân loại được quan hệ của đoạn này."}
            dec = res.get("decision", "none")
            if dec in ("none", "supports", "refutes") or (dec == "relates_to" and o["type"] != "task"):
                dec = "relates_to"
                if o["type"] == "criterion":
                    tkey = ("task", crit_task.get(o["id"]))
                    if tkey[1] is None:
                        continue
            how = f"mã {b['code']}" if b["via"] == "code" else f"bí danh “{b['matched']}” của {b['code']}"
            ev = evidence_for(db, run, v, loc)
            out.append(create_link(db, run, project_id, dec, ("evidence", ev.id), tkey, status="PROPOSED", method="RULE",
                                   rule_code="MN", confidence=0.7 if b["via"] == "code" else 0.6,
                                   rationale=f"Biên bản họp nhắc tới {how}. {res.get('rationale', '')}".strip()))
    run.finish(None, proposed=len(out))
    return out


# ------------------------------------------------------------------ LLM: đề xuất liên kết (TLC/TLX)
def _targets(db: Session, project_id: int) -> list[dict]:
    out = []
    tasks = {t.id: t for t in db.scalars(select(m.Task).where(m.Task.project_id == project_id))}
    for c in db.scalars(select(m.Criterion).where(m.Criterion.project_id == project_id)):
        if c.check:
            continue
        task = tasks.get(c.task_id)
        out.append({"type": "criterion", "id": c.id, "text": c.description,
                    "context": f"{task.code} {task.title}" if task else "", "task_id": c.task_id})
    # Atomic Claim nói tới Task/Milestone không có tiêu chí riêng (nhận định về tiêu chí đã được phủ qua tiêu chí)
    q = (select(m.AtomicClaim, m.TraceLink).join(m.TraceLink, and_(m.TraceLink.source_type == "atomic_claim",
                                                                    m.TraceLink.source_id == m.AtomicClaim.id))
         .where(m.AtomicClaim.project_id == project_id, m.TraceLink.link_type == "reports_on",
                m.TraceLink.status == "CONFIRMED"))
    for ac, lk in db.execute(q):
        if lk.target_type == "criterion":
            continue
        out.append({"type": "atomic_claim", "id": ac.id, "text": ac.text, "context": "",
                    "task_id": lk.target_id if lk.target_type == "task" else None})
    return out


def propose_links(db: Session, project_id: int, t: datetime | None = None, top_k: int = 3) -> list[m.TraceLink]:
    llm = get_llm()
    run = Run(db, project_id, "C5", "propose_links", plan=PROMPT_VERSIONS["classify"], attrs={"llm": llm.name})
    out, failed, stopped = [], 0, False
    for tg in _targets(db, project_id):
        if stopped:  # dịch vụ LLM lỗi: dừng cả vòng
            break
        pkg = retrieve(db, project_id, tg, t, top_k=top_k, exclude_types=("commit", "proposal"))
        for cand in pkg["candidates"]:
            tkey = (tg["type"], tg["id"])
            # không đề xuất lại liên kết đã có hoặc đã bị bác bỏ giữa cùng Artifact và cùng đích
            prior = db.scalar(select(m.TraceLink.id).join(m.Evidence, m.TraceLink.source_id == m.Evidence.id)
                              .where(m.TraceLink.project_id == project_id, m.TraceLink.source_type == "evidence",
                                     m.Evidence.artifact_id == cand["artifact_id"],
                                     or_(and_(m.TraceLink.target_type == tkey[0], m.TraceLink.target_id == tkey[1]),
                                         and_(m.TraceLink.link_type == "relates_to", m.TraceLink.status == "REJECTED",
                                              m.TraceLink.target_type == "task", m.TraceLink.target_id == (tg.get("task_id") or -1)))))
            if prior:
                continue
            try:
                res = llm.classify_link(tg, cand)
            except LLMError as e:
                failed += 1
                if stopped := e.unavailable:
                    break
                continue
            dec = res.get("decision", "none")
            if dec == "none":
                continue
            if dec == "relates_to":
                if not tg.get("task_id"):
                    continue
                if db.scalar(select(m.TraceLink.id).join(m.Evidence, m.TraceLink.source_id == m.Evidence.id)
                             .where(m.TraceLink.source_type == "evidence", m.Evidence.artifact_id == cand["artifact_id"],
                                    m.TraceLink.target_type == "task", m.TraceLink.target_id == tg["task_id"])):
                    continue
                tkey = ("task", tg["task_id"])
            v = db.get(m.ArtifactVersion, cand["version_id"])
            ev = evidence_for(db, run, v, cand)
            out.append(create_link(db, run, project_id, dec, ("evidence", ev.id), tkey, status="PROPOSED", method="LLM",
                                   rationale=res.get("rationale", ""), confidence=float(res.get("confidence", 0.5)),
                                   prompt_version=PROMPT_VERSIONS["classify"]))
    run.finish(None, proposed=len(out), **({"llm_failed": failed} if failed else {}), **({"stopped": True} if stopped else {}))
    return out


def proposal_stopped(db: Session, project_id: int) -> bool:
    """Lần đề xuất gần nhất có dừng giữa chừng vì dịch vụ LLM lỗi không (khi đó còn cặp chưa được xét)."""
    attrs = db.scalar(select(m.ProvActivity.attrs).where(m.ProvActivity.project_id == project_id,
                                                         m.ProvActivity.type == "propose_links")
                      .order_by(m.ProvActivity.id.desc()).limit(1))
    return bool((attrs or {}).get("stopped"))


# ------------------------------------------------------------------ MANUAL: người dùng khai báo
def needs_supervisor(link_type: str, role: str | None) -> bool:
    """LLR-04.6: liên kết làm căn cứ ủng hộ/phản bác chỉ có hiệu lực khi GVHD xác nhận; SV chỉ đề nghị được.
    relates_to (mức "liên quan") không phải căn cứ hoàn thành nên không cần."""
    return role == "supervisee" and link_type in EVIDENCE_LINKS


def manual_link(db: Session, project_id: int, user_id: int, version: m.ArtifactVersion, target: tuple[str, int],
                link_type: str, rationale: str, excerpt_query: str = "", role: str | None = None) -> m.TraceLink:
    run = Run(db, project_id, "C5", "manual_link", user_id=user_id)
    art = db.get(m.Artifact, version.artifact_id)
    loc = locate_best(art.type, art.group, version.meta.get("path", art.title), version.version, version.content,
                      excerpt_query or rationale, version.meta)
    ev = evidence_for(db, run, version, loc)
    if needs_supervisor(link_type, role):  # SV khai: chỉ là đề xuất, chờ GVHD xác nhận
        lk = create_link(db, run, project_id, link_type, ("evidence", ev.id), target, status="PROPOSED",
                         method="MANUAL", rationale=rationale, confidence=0.9)
        relate(db, project_id, "wasAttributedTo", "trace_link", lk.id, "agent", agent_for_user(db, user_id).id,
               bundle="declared")
        run.finish(None)
        return lk
    lk = create_link(db, run, project_id, link_type, ("evidence", ev.id), target, status="CONFIRMED", method="MANUAL",
                     rationale=rationale, confidence=0.9, confirmed_by=user_id)
    run.finish(None)
    return lk
