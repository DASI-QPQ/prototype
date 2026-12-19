"""Đánh giá ban đầu (Yêu cầu 5) trên kịch bản phát lại.

So sánh kết quả của hệ thống với kỳ vọng xác định trước theo thiết kế (không lấy từ đầu ra của hệ thống):
  E1  Tái dựng trạng thái ba góc nhìn tại các mốc (khớp D3 Bảng 7.8–7.10 và các tình huống S1–S6).
  E2  Sai lệch giữa các cặp góc nhìn (D3 Bảng 7.9).
  E3  Kết quả kiểm chứng nhận định nguyên tử theo thời gian.
  E4  Phát hiện của bộ quy tắc giám sát theo tình huống (độ phủ kỳ vọng; liệt kê phát hiện ngoài kỳ vọng).
  E5  Chất lượng đề xuất liên kết (precision/recall trên nhãn đúng của kịch bản; TN3 rút gọn).
  E6  Phân rã báo cáo thành nhận định nguyên tử (so với bản sinh viên đã xem lại).
  E7  Tính truy vết được: mỗi phát hiện dẫn được về quy tắc, State, bằng chứng, phiên bản Artifact và Agent.
  E8  Hai trục thời gian: "như đã biết lúc t" khác "trạng thái tại t" khi dữ liệu được ghi nhận muộn.
  E9  Tính xác định: tính lại từ cùng đầu vào cho cùng kết quả (State Engine §4.3).
  E10 Trích kế hoạch từ đề cương (LLR-02.1–02.3): so bản nháp với kế hoạch chuẩn của kịch bản.
  E11 Công việc chưa có sản phẩm (LLR-04.5) tại các mốc của kịch bản.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from .. import models as m
from ..components import state_builder
from ..components.plan_report_processor import report
from ..components.state_rules import compute_states
from ..core import now, phrase_overlap
from ..llm.base import LLMError

C, IP, NS, U = "COMPLETED", "IN_PROGRESS", "NOT_STARTED", "UNKNOWN"
SUP, REF, INS, CON = "SUPPORTED", "REFUTED", "INSUFFICIENT", "CONFLICTING"

# ------------------------------------------------------------------ kỳ vọng
# (ngày, giờ, mô tả, {mã: (ES, RS, OS, verification)})
STATE_CHECKPOINTS = [
    (21, 8.5, "Sau hạn M1 – tình huống minh họa D3 Bảng 7.8", {
        "AC1": (C, C, C, SUP), "AC2": (C, C, U, INS), "AC3": (C, U, C, SUP),
        "T1": (C, C, IP, INS), "T2": (C, U, C, SUP), "M1": (C, IP, IP, INS)}),
    (23, 9, "Lần chạy kiểm thử #101 thất bại", {"AC2": (C, C, IP, REF), "T1": (C, C, IP, REF)}),
    (26, 9, "Sau lần chạy kiểm thử #102 đạt – D3 Bảng 7.10", {
        "AC2": (C, C, C, SUP), "T1": (C, C, C, SUP), "T2": (C, U, C, SUP), "M1": (C, IP, C, SUP)}),
    (50, 11, "S3 – bằng chứng mâu thuẫn (họp giữa kỳ)", {
        "AC6": (C, C, U, CON), "T4": (C, C, U, CON), "AC4": (C, C, IP, REF), "T3": (C, C, IP, REF)}),
    (None, None, "Hiện tại (cuối kịch bản)", {
        "T1": (C, C, C, SUP), "T2": (C, U, C, SUP), "AC4": (C, C, IP, REF), "AC5": (C, C, C, SUP),
        "T3": (C, C, IP, REF), "AC6": (C, C, IP, REF), "T4": (C, C, IP, REF), "AC7": (C, U, U, INS),
        "T5": (C, C, U, INS), "T6": (C, IP, IP, INS),
        # GA1: G1 có tiêu chí mục tiêu AC9 (accuracy ≥ 0.85) bị metrics.csv (0.72) bác bỏ; G2 chưa xong M3
        "AC9": (C, U, IP, REF), "G1": (C, IP, IP, REF), "G2": (C, IP, IP, INS), "P": (C, IP, IP, REF)}),
]

DISC_CHECKPOINTS = [
    (21, 8.5, {"T1": ("CONSISTENT", "BEHIND", "BEHIND"), "T2": ("UNDETERMINED", "CONSISTENT", "UNDETERMINED"),
               "M1": ("BEHIND", "BEHIND", "CONSISTENT")}),
    (26, 9, {"M1": ("BEHIND", "CONSISTENT", "AHEAD")}),
    (None, None, {"T3": ("CONSISTENT", "BEHIND", "BEHIND"), "T6": ("BEHIND", "BEHIND", "CONSISTENT"),
                  "T5": ("CONSISTENT", "UNDETERMINED", "UNDETERMINED")}),
]

# (nội dung nhận định, ngày, giờ, verdict, reason)
VERDICTS = [
    ("Đã cài đặt hàm clean_text", 21, 8.5, SUP, None),
    ("Kiểm thử đơn vị đã chạy qua", 21, 8.5, INS, "NO_EVIDENCE"),
    ("Kiểm thử đơn vị đã chạy qua", 23, 9, REF, None),
    ("Kiểm thử đơn vị đã chạy qua", None, None, SUP, None),
    ("Đã viết mã huấn luyện src/train.py", None, None, SUP, None),
    ("Độ chính xác (accuracy) trên tập kiểm thử đạt 0.91", None, None, REF, None),
    ("Báo cáo trình bày kết quả trên 3 bộ dữ liệu", 50, 11, CON, None),
    ("Đã hoàn thành viết báo cáo thực nghiệm (T4)", 50, 11, CON, None),
    ("Báo cáo trình bày kết quả trên 3 bộ dữ liệu", None, None, REF, None),
    ("Đã hoàn thành thiết kế API phục vụ mô hình (T5)", None, None, INS, "NO_EVIDENCE"),
    ("Đang xây dựng giao diện demo (T6)", None, None, INS, "NO_EVIDENCE"),
]

# (ngày, giờ, tình huống, {(mã, quy tắc)})
FINDINGS = [
    (21, 8.5, "S0 – Report nói xong, mới có căn cứ một phần", {("T1", "MR3"), ("T1", "MR8"), ("T2", "MR7")}),
    (23, 9, "S0 – kiểm thử thất bại bác bỏ nhận định", {("T1", "MR4")}),
    (26, 9, "S0 – đã có đủ căn cứ", {("T1", "MR1"), ("M1", "MR7")}),
    (50, 11, "S1 + S3 – báo cáo không khớp kho mã; bằng chứng mâu thuẫn", {("T3", "MR4"), ("T3", "MR8"), ("T4", "MR5")}),
    (None, None, "S1, S2, S4, S5 – cuối kịch bản", {
        ("T3", "MR4"), ("T3", "MR8"), ("T5", "MR2"), ("T5", "MR10"), ("T4", "MR4"), ("T4", "MR11"),
        ("T2", "MR7"), ("T6", "MR15"), ("T6", "MR9"), ("P", "MR14"), ("T1", "MR1"), ("G1", "MR17")}),
]

# Nhãn đúng cho đề xuất liên kết: tiền tố đường dẫn Artifact -> các đích hợp lệ
LINK_GOLD = {
    "docs/experiment_report.md": {"AC6", "T4", "AC9"}, "ui/": {"AC8", "T6"}, "results/metrics.csv": {"AC4", "T3", "AC9"},
    "src/train.py": {"AC5", "T3"}, "src/preprocess.py": {"AC1", "T1"}, "tests/test_preprocess.py": {"AC2", "T1"},
    "data/labels.csv": {"AC3", "T2"}, "bien_ban_hop_tuan_6.md": {"AC6", "T4", "AC4", "T3", "AC9"}, "README.md": set(),
}
LINK_MUST = {("docs/experiment_report.md", "AC6")}


# ------------------------------------------------------------------ tiện ích
def _codes(db: Session, pid: int) -> dict[tuple, str]:
    out = {}
    for model, t in ((m.Criterion, "criterion"), (m.Task, "task"), (m.Milestone, "milestone"), (m.Goal, "goal")):
        for o in db.scalars(select(model).where(model.project_id == pid)):
            out[(t, o.id)] = o.code
    out[("project", pid)] = "P"
    return out


def _check(cid, desc, expected, actual) -> dict:
    return {"id": cid, "desc": desc, "expected": expected, "actual": actual, "pass": expected == actual}


def _artifact_path(a: m.Artifact) -> str:
    return a.uri.split(":", 1)[1] if ":" in a.uri and not a.uri.startswith("upload:") else a.uri.removeprefix("upload:")


def run_evaluation(db: Session, pid: int) -> dict:
    p = db.get(m.Project, pid)
    base = p.start_date
    T = lambda d, h: base + timedelta(days=d, hours=h) if d is not None else None
    codes = _codes(db, pid)
    sections = []

    # E1, E2
    e1, e2 = [], []
    for d, h, label, exp in STATE_CHECKPOINTS:
        rows = {r["code"]: r for r in state_builder.state_table(db, pid, T(d, h))["rows"]}
        for code, (es, rs, os_, ver) in exp.items():
            r = rows.get(code)
            act = (r["ES"]["progress"], r["RS"]["progress"], r["OS"]["progress"], r["OS"]["verification"]) if r and r["OS"] else None
            e1.append(_check(f"E1-{d or 'now'}-{code}", f"{label}: {code} ⟨ES, RS, OS, verification⟩",
                             [es, rs, os_, ver], list(act) if act else None))
    for d, h, exp in DISC_CHECKPOINTS:
        rows = {r["code"]: r for r in state_builder.state_table(db, pid, T(d, h))["rows"]}
        for code, triple in exp.items():
            r = rows.get(code)
            act = [r["discrepancies"][k] for k in ("ES-RS", "ES-OS", "RS-OS")] if r else None
            e2.append(_check(f"E2-{d or 'now'}-{code}", f"Ngày {d if d is not None else 'hiện tại'}: {code} sai lệch ⟨ES-RS, ES-OS, RS-OS⟩",
                             list(triple), act))
    sections.append({"id": "E1", "name": "Tái dựng trạng thái ba góc nhìn", "checks": e1})
    sections.append({"id": "E2", "name": "Sai lệch giữa các góc nhìn (D3 Bảng 7.9)", "checks": e2})

    # E3
    e3 = []
    acs = {a.text: a for a in db.scalars(select(m.AtomicClaim).where(m.AtomicClaim.project_id == pid))}
    for text, d, h, verdict, reason in VERDICTS:
        ac = acs.get(text)
        t = T(d, h)
        act = None
        if ac:
            q = select(m.VerificationResult).where(m.VerificationResult.atomic_claim_id == ac.id)
            if t:
                q = q.where(m.VerificationResult.verified_at <= t,
                            or_(m.VerificationResult.invalidated_at.is_(None), m.VerificationResult.invalidated_at > t))
            else:
                q = q.where(m.VerificationResult.invalidated_at.is_(None))
            vr = db.scalar(q.order_by(m.VerificationResult.verified_at.desc()).limit(1))
            act = [vr.verdict, vr.reason] if vr else None
        e3.append(_check(f"E3-{d or 'now'}-{len(e3)}", f"“{text}” – ngày {d if d is not None else 'hiện tại'}",
                         [verdict, reason], act))
    sections.append({"id": "E3", "name": "Kiểm chứng nhận định nguyên tử", "checks": e3})

    # E4
    e4, f_tp, f_exp, extras = [], 0, 0, []
    for d, h, label, exp in FINDINGS:
        t = T(d, h)
        q = select(m.SignalRecord).where(m.SignalRecord.project_id == pid)
        if t:
            q = q.where(m.SignalRecord.raised_at <= t, or_(m.SignalRecord.resolved_at.is_(None), m.SignalRecord.resolved_at > t))
        else:
            q = q.where(m.SignalRecord.resolved_at.is_(None))
        got = {(codes.get((f.object_type, f.object_id), "?"), f.risk_flag) for f in db.scalars(q)}
        for code, rule in sorted(exp):
            f_exp += 1
            ok = (code, rule) in got
            f_tp += ok
            e4.append({"id": f"E4-{d or 'now'}-{code}-{rule}", "desc": f"{label}: {rule} trên {code}",
                       "expected": True, "actual": ok, "pass": ok})
        extras.append({"at": d, "label": label, "unexpected": sorted(f"{c}:{r}" for c, r in got - exp)})
    sections.append({"id": "E4", "name": "Phát hiện theo tình huống", "checks": e4, "extra": extras})

    # E5
    e5 = []
    props = list(db.execute(select(m.TraceLink, m.Evidence, m.Artifact)
                            .join(m.Evidence, and_(m.TraceLink.source_type == "evidence", m.TraceLink.source_id == m.Evidence.id))
                            .join(m.Artifact, m.Artifact.id == m.Evidence.artifact_id)
                            .where(m.TraceLink.project_id == pid, m.TraceLink.method == "LLM")))
    correct, found = 0, set()
    claim_target = {}
    for lk in db.scalars(select(m.TraceLink).where(m.TraceLink.project_id == pid, m.TraceLink.link_type == "reports_on")):
        claim_target[lk.source_id] = codes.get((lk.target_type, lk.target_id))
    rows = []
    for lk, ev, art in props:
        path = _artifact_path(art)
        tcode = claim_target.get(lk.target_id) if lk.target_type == "atomic_claim" else codes.get((lk.target_type, lk.target_id))
        gold = next((v for k, v in LINK_GOLD.items() if path.startswith(k)), set())
        ok = tcode in gold
        correct += ok
        found.add((path, tcode))
        rows.append({"link_id": lk.id, "artifact": path, "target": tcode, "type": lk.link_type, "status": lk.status,
                     "confidence": lk.confidence, "correct": ok})
    precision = round(correct / len(props), 3) if props else None
    must_hit = sum(1 for x in LINK_MUST if x in found)
    reviewed = [r for r in rows if r["status"] != "PROPOSED"]
    e5.append({"id": "E5-recall", "desc": "Đề xuất được liên kết bắt buộc (báo cáo thực nghiệm → AC6)",
               "expected": len(LINK_MUST), "actual": must_hit, "pass": must_hit == len(LINK_MUST)})
    e5.append({"id": "E5-precision", "desc": "Tỷ lệ đề xuất có đích hợp lệ (precision) ≥ 0.6", "expected": "≥ 0.6",
               "actual": precision, "pass": precision is not None and precision >= 0.6})
    sections.append({"id": "E5", "name": "Đề xuất liên kết (LLM)", "checks": e5, "proposals": rows,
                     "metrics": {"proposed": len(props), "correct": correct, "precision": precision,
                                 "reviewed": len(reviewed)}})

    # E6
    from ..seed.scenario import REPORTS
    e6, tp, n_exp, n_got = [], 0, 0, 0
    for r in REPORTS:
        try:
            draft = report.parse_report(db, pid, r["content"])
        except LLMError as e:  # nhóm khác không cần LLM vẫn được chấm
            e6.append({"id": f"E6-{r['day']}", "desc": f"Report ngày {r['day']}: “{r['content'][:70]}…”",
                       "expected": "phân rã được", "actual": e.user_message, "pass": False})
            continue
        got = [(a.get("target_code"), a.get("reported_progress")) for c in draft for a in c["atomic"]]
        exp = [(a["target_code"], a["reported_progress"]) for c in r["claims"] for a in c["atomic"]]
        hit = sum(1 for x in exp if x in got)
        tp += hit
        n_exp += len(exp)
        n_got += len(got)
        e6.append({"id": f"E6-{r['day']}", "desc": f"Report ngày {r['day']}: “{r['content'][:70]}…”", "expected": exp,
                   "actual": got, "pass": hit == len(exp)})
    db.rollback()  # parse_report ghi Activity; không lưu khi đánh giá
    sections.append({"id": "E6", "name": "Phân rã báo cáo thành nhận định nguyên tử", "checks": e6,
                     "metrics": {"recall": round(tp / n_exp, 3) if n_exp else None,
                                 "precision": round(tp / n_got, 3) if n_got else None}})

    # E7
    from ..api.trace import _graph
    e7 = []
    for f in db.scalars(select(m.SignalRecord).where(m.SignalRecord.project_id == pid, m.SignalRecord.resolved_at.is_(None),
                                                m.SignalRecord.severity != "info")):
        g = _graph(db, [("signal_record", f.id)], 8, max_nodes=400)
        types = {n["type"] for n in g["nodes"]}
        need = {"rule", "state"}
        ver = f.package["state_basis"].get("verification")
        if ver in (SUP, REF, CON) or f.risk_flag in ("MR11",):
            need |= {"evidence", "artifact_version", "agent"}
        if f.package["evidence_basis"]["claims"]:
            need |= {"atomic_claim"}
        missing = sorted(need - types)
        code = codes.get((f.object_type, f.object_id), "?")
        e7.append({"id": f"E7-{f.id}", "desc": f"{f.risk_flag} trên {code}: chuỗi truy vết gồm {', '.join(sorted(need))}",
                   "expected": [], "actual": missing, "pass": not missing})
    sections.append({"id": "E7", "name": "Tính truy vết được của phát hiện", "checks": e7})

    # E8
    t31 = T(31, 12)
    known = {r["code"]: r for r in state_builder.state_table(db, pid, t31)["rows"]}
    prev = {r["code"]: r for r in state_builder.preview_at(db, pid, t31)["rows"]}
    e8 = [_check("E8-known", "AC5 OS “như đã biết lúc” ngày 31 (commit chưa được thu)", U, known["AC5"]["OS"]["progress"]),
          _check("E8-preview", "AC5 OS “trạng thái tại” ngày 31 (tính lại theo thời điểm sự việc)", C, prev["AC5"]["OS"]["progress"])]
    sections.append({"id": "E8", "name": "Hai trục thời gian", "checks": e8})

    # E9
    plan, _ = state_builder.plan_at(db, pid, now())
    claims, links, verifs = state_builder.load_facts(db, pid)
    t_last = p.last_computed_at or now()
    a = compute_states(plan, t_last, claims, links, verifs)
    b = compute_states(plan, t_last, list(reversed(claims)), list(reversed(links)), list(reversed(verifs)))
    stored = {(s.object_type, s.object_id, s.perspective): (s.progress, s.verification if s.perspective == "OS" else None)
              for s in db.scalars(select(m.State).where(m.State.project_id == pid, m.State.valid_to.is_(None)))}
    same_order = all(a[k][p_].signature() == b[k][p_].signature() for k in a for p_ in a[k])
    mism = [f"{codes.get(k)}:{p_}" for k in a for p_ in a[k]
            if stored.get((k[0], k[1], p_)) != (a[k][p_].progress, a[k][p_].verification if p_ == "OS" else None)]
    e9 = [_check("E9-order", "Kết quả không phụ thuộc thứ tự đầu vào", True, same_order),
          _check("E9-stored", "State đã lưu = tính lại từ đầu vào hiện có", [], mism)]
    sections.append({"id": "E9", "name": "Tính xác định và tính lại", "checks": e9})

    # E10
    try:
        e10, e10_metrics = _plan_extraction(db, p)
    except LLMError as e:
        e10_metrics = {"item_recall": None, "due_accuracy": None, "assignee_accuracy": None}
        e10 = [_check("E10-llm", "Trích được kế hoạch từ đề cương mẫu", "trích được", e.user_message)]
    sections.append({"id": "E10", "name": "Trích kế hoạch từ đề cương", "checks": e10, "metrics": e10_metrics})

    # E11
    from ..components.state_analyzer import coverage

    e11 = []
    for d, h, label, exp in COVERAGE_CHECKPOINTS:
        got = sorted(x["code"] for x in coverage(db, pid, T(d, h))["tasks_without_artifacts"])
        e11.append(_check(f"E11-{d or 'now'}", f"{label}: công việc chưa có sản phẩm", exp, got))
    sections.append({"id": "E11", "name": "Công việc chưa có sản phẩm", "checks": e11})

    total = sum(len(s["checks"]) for s in sections)
    passed = sum(c["pass"] for s in sections for c in s["checks"])
    for s in sections:
        s["passed"] = sum(c["pass"] for c in s["checks"])
        s["total"] = len(s["checks"])
    return {"project_id": pid, "evaluated_at": now().isoformat(), "passed": passed, "total": total,
            "metrics": {"finding_recall": round(f_tp / f_exp, 3) if f_exp else None,
                        "link_precision": precision,
                        "decomposition_recall": sections[5]["metrics"]["recall"],
                        "plan_extraction_recall": e10_metrics["item_recall"]},
            "sections": sections}


# (ngày, giờ, mô tả, công việc chưa có sản phẩm) – theo thiết kế kịch bản: T3 có train.py từ ngày 30 (S6),
# T4 có báo cáo thực nghiệm giữa kỳ, T6 có mã giao diện sau họp giữa kỳ (S5), T5 không có sản phẩm nào (S2).
COVERAGE_CHECKPOINTS = [
    (21, 8.5, "Sau hạn M1 (chỉ T1, T2 đã có sản phẩm)", ["T3", "T4", "T5", "T6"]),
    (50, 11, "Họp giữa kỳ", ["T5", "T6"]),
    (None, None, "Hiện tại", ["T5"]),
]

# Phụ thuộc mà đề cương mẫu nói rõ bằng lời (“sau khi có …”); các phụ thuộc khác của kế hoạch chuẩn không có trong văn bản.
DECLARED_DEPS = {"T3": ["T1", "T2"]}


def _plan_extraction(db: Session, p: m.Project) -> tuple[list[dict], dict]:
    from ..components.plan_report_processor import proposal
    from ..seed.scenario import plan_spec, proposal_md

    gold = plan_spec(start=p.start_date)
    got = proposal.extract(db, p.id, proposal_md(p.start_date))["spec"]

    def match(gold_items, got_items, key) -> dict:
        """Ghép mỗi mục chuẩn với mục trích được giống nhất (độ trùng ≥ 0.5), mỗi mục chỉ dùng một lần."""
        out, used = {}, set()
        for g in gold_items:
            best = max(((phrase_overlap(g[key], x[key]), k) for k, x in enumerate(got_items) if k not in used), default=(0, None))
            if best[0] >= 0.5:
                used.add(best[1])
                out[g["code"]] = got_items[best[1]]
        return out

    mg = match(gold["goals"], got["goals"], "description")
    mm = match(gold["milestones"], got["milestones"], "name")
    mt = match(gold["tasks"], got["tasks"], "title")
    gold_crit = [c for t in gold["tasks"] for c in t["criteria"]]
    mc = match(gold_crit, [c for t in got["tasks"] for c in t["criteria"]], "description")
    code_of = {x["code"]: g for g, x in mm.items()}       # mã mốc trích được -> mã mốc chuẩn
    tcode_of = {x["code"]: g for g, x in mt.items()}
    goal_of = {x["code"]: g for g, x in mg.items()}

    due_ok = [g["code"] for g in gold["milestones"] if g["code"] in mm and mm[g["code"]]["due"]
              and mm[g["code"]]["due"][:10] == g["due"][:10]]
    ms_goal_ok = [g["code"] for g in gold["milestones"] if g["code"] in mm
                  and sorted(goal_of.get(x) for x in mm[g["code"]]["goals"]) == sorted(g["goals"])]
    t_ms_ok = [g["code"] for g in gold["tasks"] if g["code"] in mt and code_of.get(mt[g["code"]]["milestone"]) == g["milestone"]]
    t_who_ok = [g["code"] for g in gold["tasks"] if g["code"] in mt and mt[g["code"]]["assignee"] == g["assignee"]]
    dep_ok = [f"{t}→{d}" for t, ds in DECLARED_DEPS.items() for d in ds
              if t in mt and d in {tcode_of.get(x) for x in mt[t]["depends_on"]}]
    n_dep = sum(len(v) for v in DECLARED_DEPS.values())
    extra = len(got["tasks"]) - len(mt)

    r = lambda a, b: round(a / b, 3) if b else None
    checks = [
        _check("E10-goals", "Mục tiêu trích đủ", len(gold["goals"]), len(mg)),
        _check("E10-milestones", "Giai đoạn trích đủ, đúng hạn", [len(gold["milestones"])] * 2, [len(mm), len(due_ok)]),
        _check("E10-ms-goal", "Giai đoạn hướng tới đúng mục tiêu", len(gold["milestones"]), len(ms_goal_ok)),
        _check("E10-tasks", "Công việc trích đủ, không thừa", [len(gold["tasks"]), 0], [len(mt), extra]),
        _check("E10-task-ms", "Công việc thuộc đúng giai đoạn", len(gold["tasks"]), len(t_ms_ok)),
        _check("E10-assignee", "Người phụ trách đúng", len(gold["tasks"]), len(t_who_ok)),
        _check("E10-criteria", "Tiêu chí nghiệm thu trích đủ", len(gold_crit), len(mc)),
        _check("E10-deps", "Phụ thuộc nêu trong đề cương được nhận ra", n_dep, len(dep_ok)),
    ]
    items = len(gold["goals"]) + len(gold["milestones"]) + len(gold["tasks"]) + len(gold_crit)
    metrics = {"item_recall": r(len(mg) + len(mm) + len(mt) + len(mc), items),
               "due_accuracy": r(len(due_ok), len(gold["milestones"])),
               "assignee_accuracy": r(len(t_who_ok), len(gold["tasks"]))}
    return checks, metrics
