"""Danh mục tình huống bổ sung và đánh giá hai lớp (góp ý GVHD, ý 5).

Mỗi tình huống là một đề tài nhỏ, dựng bằng đúng các hàm của luồng xử lý thật (tiếp nhận kế hoạch, thu commit
và lần chạy kiểm thử, nộp báo cáo, C5–C10), trên đồng hồ mô phỏng. Kỳ vọng nằm ở `cases_expected.json`, được lập
và commit trước khi chạy; mô-đun này không sinh hay sửa kỳ vọng.

  Lớp 1 – tính đúng: đầu ra so với `expected` (trạng thái, sai lệch, phát hiện, giới hạn của kết luận).
  Lớp 2 – giá trị phương pháp (sơ bộ): so hai cách đọc với `truth` (sự thật nền do người thiết kế tình huống quy định):
    chỉ đọc báo cáo (RS) và EGRS (OS + kết luận kiểm chứng). Câu trả lời true / false / null (không kết luận).
    Thêm: phát hiện mang tính khẳng định tiêu cực (MR4, MR8, MR9, MR17) mâu thuẫn với sự thật -> cảnh báo nhầm.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .. import models as m
from ..components import artifact_collector, pipeline, state_builder
from ..components.plan_report_processor import plan, report
from ..components.provenance import Run
from ..core import find_codes, simulated_time
from ..seed.scenario import base_day, email

EXPECTED_FILE = Path(__file__).with_name("cases_expected.json")


def load_expected() -> dict:
    return json.loads(EXPECTED_FILE.read_text(encoding="utf-8"))


# ------------------------------------------------------------------ dựng đề tài nhỏ
class MiniProject:
    def __init__(self, db: Session, case_id: str, lect: m.User, student: m.User, source_status: str = "CONNECTED"):
        self.db, self.case_id, self.lect, self.student = db, case_id, lect, student
        self.base = base_day()
        self.repo = f"egrs-cases/{case_id.lower()}"
        self.n = 0
        self.last_sha = ""
        p = m.Project(title=f"[Tình huống {case_id}] đề tài mẫu", description="Đề tài nhỏ dùng cho danh mục tình huống đánh giá.",
                      owner_id=lect.id,
                      start_date=self.D(0, 0), end_date=self.D(30, 17), created_at=self.D(0, 8))
        db.add(p)
        db.flush()
        self.pid = p.id
        db.add_all([m.ProjectMember(project_id=p.id, user_id=lect.id, role="supervisor"),
                    m.ProjectMember(project_id=p.id, user_id=student.id, role="supervisee")])
        db.add(m.SourceConnection(project_id=p.id, kind="github", status=source_status, cursor={},
                                  config={"repo": self.repo, "note": "Kho mô phỏng của danh mục tình huống"},
                                  last_error="401 Bad credentials" if source_status == "ERROR" else None,
                                  last_sync_at=self.D(0, 8)))
        db.commit()

    def D(self, day: float, hour: float = 9) -> datetime:
        return self.base + timedelta(days=day, hours=hour)

    def plan(self, spec: dict):
        with simulated_time(self.D(0, 9)):
            plan.save_plan(self.db, self.pid, spec, self.lect.id, "Kế hoạch của tình huống", effective_from=self.D(0, 0),
                             approved_by=self.lect.id)
            pipeline.on_plan(self.db, self.pid)
            self.db.commit()

    def commit(self, day: float, message: str, files: dict[str, str], hour: float = 10):
        self.n += 1
        self.last_sha = hashlib.sha1(f"{self.repo}-{self.n}".encode()).hexdigest()
        with simulated_time(self.D(day, hour)):
            run = Run(self.db, self.pid, "C1", "collect_github", attrs={"repo": self.repo, "mode": "cases"})
            vs = artifact_collector.ingest_commit(self.db, run, self.pid, "github", self.repo, {
                "sha": self.last_sha, "message": message, "branch": "main", "author": self.student.github_login,
                "author_email": self.student.email, "date": self.D(day, hour), "files": files})
            run.finish(None, versions=len(vs))
            pipeline.on_artifacts(self.db, self.pid, vs)
            self.db.commit()

    def test_run(self, day: float, run_id: int, test_file: str, results: list[tuple[str, str]], hour: float = 11):
        with simulated_time(self.D(day, hour)):
            run = Run(self.db, self.pid, "C1", "collect_github", attrs={"repo": self.repo, "mode": "cases"})
            vs = artifact_collector.ingest_test_run(self.db, run, self.pid, "github", self.repo, {
                "run_id": run_id, "commit": self.last_sha, "workflow": "CI",
                "conclusion": "success" if all(o == "passed" for _, o in results) else "failure",
                "date": self.D(day, hour), "tests": [{"test": f"{test_file}::{n}", "outcome": o} for n, o in results]})
            run.finish(None, versions=len(vs))
            pipeline.on_artifacts(self.db, self.pid, vs)
            self.db.commit()

    def report(self, day: float, content: str, atoms: list[tuple[str, str, str]]):
        """atoms = [(nội dung, mã đối tượng, mức tiến triển)] – bản phân rã sinh viên đã xem lại."""
        claims = [{"text": content, "atomic": [{"text": t, "target_code": c, "reported_progress": p, "claim_type": "progress",
                                                "explicit_code": c in find_codes(t)} for t, c, p in atoms]}]
        with simulated_time(self.D(day, 16)):
            report.submit_report(self.db, self.pid, self.student.id, f"Kỳ báo cáo ngày {day}", content, claims)
            pipeline.on_report(self.db, self.pid)
            self.db.commit()

    def evaluate_at(self, day: float) -> datetime:
        t = self.D(day, 9)
        with simulated_time(t):
            pipeline.tick(self.db, self.pid, snapshot_due=False)
            self.db.commit()
        return t


def _plan(task: dict, goal: dict | None = None, m_due: float = 10, case: MiniProject | None = None) -> dict:
    iso = lambda d, h=17: case.D(d, h).isoformat()
    return {
        "goals": [goal or {"code": "G1", "description": "Hoàn thành chức năng của tình huống", "priority": 1}],
        "milestones": [{"code": "M1", "name": "Mốc của tình huống", "due": iso(m_due), "goals": ["G1"], "criteria": []}],
        "tasks": [{"milestone": "M1", "assignee": case.student.email, "depends_on": [], **task}],
    }


def _code_task(case: MiniProject, start: float = 0, due: float = 10) -> dict:
    return {"code": "T1", "title": "Cài đặt hàm chuẩn hóa văn bản", "description": "Hàm normalize và kiểm thử đơn vị",
            "start": case.D(start, 9).isoformat(), "due": case.D(due, 17).isoformat(),
            "output_paths": ["src/feature.py", "tests/test_feature.py"],
            "criteria": [
                {"code": "AC1", "description": "Có hàm normalize trong src/feature.py", "verification_method": "Kiểm tra mã nguồn",
                 "check": {"kind": "symbol_exists", "path": "src/feature.py", "symbol": "normalize"}},
                {"code": "AC2", "description": "Kiểm thử đơn vị của hàm normalize chạy qua", "verification_method": "Kết quả CI",
                 "check": {"kind": "test_pass", "test": "tests/test_feature.py"}}]}


FEATURE = 'def normalize(text: str) -> str:\n    """Chuẩn hóa văn bản: chữ thường, bỏ khoảng trắng thừa."""\n    return " ".join(text.lower().split())\n'
FEATURE_BUGGY = 'def normalize(text: str) -> str:\n    return text.lower()\n'
TESTS = ('from src.feature import normalize\n\n\ndef test_lower():\n    assert normalize("ABC") == "abc"\n\n\n'
         'def test_spaces():\n    assert normalize(" a  b ") == "a b"\n')
REPORT_CODE = ("Đã cài đặt hàm normalize và kiểm thử đơn vị đã chạy qua.",
               [("Đã cài đặt hàm normalize", "AC1", "COMPLETED"), ("Kiểm thử đơn vị đã chạy qua", "AC2", "COMPLETED")])


def case_N1(c: MiniProject):
    c.plan(_plan(_code_task(c), case=c))
    c.commit(3, "[T1] Thêm hàm normalize", {"src/feature.py": FEATURE})
    c.commit(5, "[T1] Thêm kiểm thử đơn vị", {"tests/test_feature.py": TESTS})
    c.test_run(5, 1, "tests/test_feature.py", [("test_lower", "passed"), ("test_spaces", "passed")])
    c.report(8, *REPORT_CODE)


def case_N2(c: MiniProject):
    c.plan(_plan(_code_task(c, start=15, due=25), m_due=25, case=c))


def case_N3(c: MiniProject):
    c.plan(_plan(_code_task(c), case=c))
    c.commit(3, "[T1] Bản đầu hàm normalize", {"src/feature.py": FEATURE})
    c.report(4, "Đang cài đặt hàm chuẩn hóa văn bản T1.", [("Đang cài đặt hàm chuẩn hóa văn bản (T1)", "T1", "IN_PROGRESS")])


def case_TB1(c: MiniProject):
    task = {"code": "T1", "title": "Đọc và tóm tắt tài liệu liên quan", "description": "Đọc và tóm tắt 10 bài báo",
            "start": c.D(0, 9).isoformat(), "due": c.D(10, 17).isoformat(), "output_paths": ["docs/literature/*"],
            "criteria": [{"code": "AC1", "description": "Có bản tóm tắt 10 bài báo liên quan", "verification_method": "Giảng viên đọc",
                          "check": None}]}
    c.plan(_plan(task, case=c))
    # sinh viên ghi chép tay, không có sản phẩm nào trong kho
    c.report(8, "Đã hoàn thành đọc và tóm tắt 10 bài báo T1.", [("Đã hoàn thành đọc và tóm tắt 10 bài báo (T1)", "T1", "COMPLETED")])


def case_TB2(c: MiniProject):
    c.plan(_plan(_code_task(c), case=c))
    c.commit(3, "[T1] Thêm hàm normalize", {"src/feature.py": FEATURE_BUGGY})
    c.report(8, "Đã cài đặt hàm normalize; hàm chạy đúng và kiểm thử đã qua.",
             [("Đã cài đặt hàm normalize", "AC1", "COMPLETED"), ("Hàm normalize chạy đúng, kiểm thử đã qua", "AC2", "COMPLETED")])


def case_TB3(c: MiniProject):
    c.plan(_plan(_code_task(c), case=c))
    # sinh viên đã commit thật, nhưng kết nối kho lỗi nên không thu được gì
    c.report(8, *REPORT_CODE)


def case_KL1(c: MiniProject):
    task = {"code": "T1", "title": "Thiết kế giao diện", "description": "Bản thiết kế các màn hình chính",
            "start": c.D(0, 9).isoformat(), "due": c.D(10, 17).isoformat(), "output_paths": ["docs/ui_design.md"],
            "criteria": [{"code": "AC1", "description": "Bản thiết kế giao diện được giảng viên chấp nhận",
                          "verification_method": "Giảng viên xem xét", "check": None}]}
    c.plan(_plan(task, case=c))
    c.commit(4, "[T1] Thêm bản thiết kế giao diện", {"docs/ui_design.md": "# Thiết kế giao diện\n\n## Màn hình nhập văn bản\nÔ nhập, nút Phân loại.\n\n## Màn hình kết quả\nNhãn dự đoán và độ tin cậy.\n"})
    c.report(8, "Đã hoàn thành thiết kế giao diện T1.", [("Đã hoàn thành thiết kế giao diện (T1)", "T1", "COMPLETED")])


def case_MT1(c: MiniProject):
    goal = {"code": "G1", "description": "Mô hình phân loại đạt accuracy ≥ 0.85", "priority": 1,
            "criteria": [{"code": "AC9", "description": "Accuracy trên tập kiểm thử ≥ 0.85", "verification_method": "Đọc results/metrics.csv",
                          "check": {"kind": "metric_threshold", "path": "results/metrics.csv", "metric": "accuracy", "min": 0.85}}]}
    task = {"code": "T1", "title": "Huấn luyện mô hình", "description": "Huấn luyện và đánh giá mô hình",
            "start": c.D(0, 9).isoformat(), "due": c.D(10, 17).isoformat(), "output_paths": ["src/train.py", "results/*"],
            "criteria": [
                {"code": "AC1", "description": "Có mã huấn luyện src/train.py", "verification_method": "Kiểm tra kho mã",
                 "check": {"kind": "file_exists", "path": "src/train.py"}},
                {"code": "AC2", "description": "Có kết quả đánh giá results/metrics.csv", "verification_method": "Kiểm tra kho mã",
                 "check": {"kind": "file_exists", "path": "results/metrics.csv"}}]}
    c.plan(_plan(task, goal, case=c))
    c.commit(3, "[T1] Thêm mã huấn luyện", {"src/train.py": '"""Huấn luyện mô hình."""\n\ndef train(x, y):\n    return None\n'})
    c.commit(6, "[T1] Lưu kết quả đánh giá", {"results/metrics.csv": "split,accuracy,f1\ntest,0.78,0.75\n"})
    c.report(8, "Đã viết mã huấn luyện và lưu kết quả đánh giá.",
             [("Đã viết mã huấn luyện src/train.py", "AC1", "COMPLETED"), ("Đã lưu kết quả đánh giá", "AC2", "COMPLETED")])


def case_MT2(c: MiniProject):
    goal = {"code": "G1", "description": "Người dùng hài lòng với hệ thống", "priority": 1}
    task = {"code": "T1", "title": "Chuẩn bị phiếu khảo sát", "description": "Phiếu khảo sát mức hài lòng",
            "start": c.D(0, 9).isoformat(), "due": c.D(10, 17).isoformat(), "output_paths": ["docs/survey_form.md"],
            "criteria": [{"code": "AC1", "description": "Có phiếu khảo sát docs/survey_form.md", "verification_method": "Kiểm tra kho",
                          "check": {"kind": "file_exists", "path": "docs/survey_form.md"}}]}
    c.plan(_plan(task, goal, case=c))
    c.commit(4, "[T1] Thêm phiếu khảo sát", {"docs/survey_form.md": "# Phiếu khảo sát mức hài lòng\n\n1. Hệ thống dễ dùng (1–5)\n"})
    c.report(8, "Đã chuẩn bị phiếu khảo sát.", [("Đã chuẩn bị phiếu khảo sát", "AC1", "COMPLETED")])


CASES = {"N1": case_N1, "N2": case_N2, "N3": case_N3, "TB1": case_TB1, "TB2": case_TB2, "TB3": case_TB3,
         "KL1": case_KL1, "MT1": case_MT1, "MT2": case_MT2}


# ------------------------------------------------------------------ đọc kết quả
def _check(cid: str, desc: str, expected, actual) -> dict:
    return {"id": cid, "desc": desc, "expected": expected, "actual": actual, "pass": expected == actual}


def _rows(db: Session, pid: int, t: datetime | None) -> dict[str, dict]:
    return {r["code"]: r for r in state_builder.state_table(db, pid, t)["rows"]}


def _open_signals(db: Session, pid: int, t: datetime | None) -> list[m.SignalRecord]:
    q = select(m.SignalRecord).where(m.SignalRecord.project_id == pid)
    if t:
        q = q.where(m.SignalRecord.raised_at <= t, or_(m.SignalRecord.resolved_at.is_(None), m.SignalRecord.resolved_at > t))
    else:
        q = q.where(m.SignalRecord.resolved_at.is_(None))
    return list(db.scalars(q))


def _code_of(db: Session, pid: int, f: m.SignalRecord) -> str:
    model = {"task": m.Task, "milestone": m.Milestone, "goal": m.Goal, "criterion": m.Criterion}.get(f.object_type)
    return db.get(model, f.object_id).code if model else "P"


def _answers(row: dict | None, code: str) -> tuple[bool | None, bool | None]:
    """(chỉ đọc báo cáo, EGRS) cho câu hỏi 'đã hoàn thành đúng yêu cầu / đã đạt mục tiêu?'."""
    if not row or not row.get("OS"):
        return None, None
    rs = row["RS"]["progress"]
    report = True if rs == "COMPLETED" else False if rs in ("IN_PROGRESS", "NOT_STARTED") else None
    os_, ver = row["OS"]["progress"], row["OS"]["verification"]
    egrs = True if (os_ == "COMPLETED" and ver == "SUPPORTED") else False if ver == "REFUTED" else None
    return report, egrs


def _grade(answer: bool | None, truth: bool | None) -> str:
    if truth is None:
        return "không áp dụng"
    if answer is None:
        return "không kết luận"
    return "đúng" if answer == truth else "sai"


def _layer2(db: Session, pid: int, t: datetime | None, code: str, truth: dict, findings: list[tuple[str, str, str]],
            accusations: dict) -> dict:
    row = _rows(db, pid, t).get(code)
    report, egrs = _answers(row, code)
    key = "goal_met" if "goal_met" in truth else "done"
    mine = [(r, sev) for c, r, sev in findings if c == code]
    false_alarms = [r for r, _ in mine if r in accusations and truth.get(accusations[r][0]) is not None
                    and truth[accusations[r][0]] != accusations[r][1]]
    return {"code": code, "question": "Mục tiêu đã đạt?" if key == "goal_met" else "Đã hoàn thành đúng yêu cầu?",
            "truth": truth.get(key), "report_only": report, "egrs": egrs,
            "report_only_grade": _grade(report, truth.get(key)), "egrs_grade": _grade(egrs, truth.get(key)),
            "report_accurate": truth.get("report_accurate"),
            "flagged": sorted({r for r, sev in mine if sev in ("warning", "high")}),
            "false_alarms": false_alarms}


def run_case(db: Session, case_id: str, spec: dict, lect: m.User, student: m.User, accusations: dict) -> dict:
    c = MiniProject(db, case_id, lect, student, source_status="ERROR" if case_id == "TB3" else "CONNECTED")
    CASES[case_id](c)
    t = c.evaluate_at(spec.get("eval_day", 12))
    exp = spec["expected"]
    rows = _rows(db, c.pid, t)
    checks = []
    for code, want in exp["states"].items():
        r = rows.get(code)
        got = [r["ES"]["progress"], r["RS"]["progress"], r["OS"]["progress"], r["OS"]["verification"],
               r["OS"].get("reason")] if r and r.get("OS") else None
        checks.append(_check(f"{case_id}-{code}", f"{code} ⟨ES, RS, OS, kết luận, lý do⟩", want, got))
    for code, want in exp["discrepancies"].items():
        r = rows.get(code)
        got = [r["discrepancies"][k] for k in ("ES-RS", "ES-OS", "RS-OS")] if r else None
        checks.append(_check(f"{case_id}-{code}-dis", f"{code} sai lệch ⟨ES-RS, ES-OS, RS-OS⟩", want, got))
    fs = _open_signals(db, c.pid, t)
    got_f = sorted([_code_of(db, c.pid, f), f.risk_flag] for f in fs)
    checks.append(_check(f"{case_id}-findings", "Tập phát hiện đang mở", sorted(exp["findings"]), got_f))
    by_key = {f"{_code_of(db, c.pid, f)}:{f.risk_flag}": f for f in fs}
    for fk, needles in exp.get("limits", {}).items():
        f = by_key.get(fk)
        lim = " ".join((f.package or {}).get("limits", [])) if f else ""
        checks.append(_check(f"{case_id}-{fk}-limits", f"Giới hạn của kết luận ở {fk} có: {', '.join(needles)}",
                             True, bool(f) and all(n in lim for n in needles)))
    findings = [(_code_of(db, c.pid, f), f.risk_flag, f.severity) for f in fs]
    l2 = [{"case": case_id, **_layer2(db, c.pid, t, code, truth, findings, accusations)}
          for code, truth in spec["truth"].items() if truth.get("goal_met") is not None or "done" in truth]
    return {"id": case_id, "group": spec["group"], "title": spec["title"], "project_id": c.pid, "at": t.isoformat(),
            "checks": checks, "passed": sum(x["pass"] for x in checks), "total": len(checks),
            "findings": [{"code": a, "rule": b, "severity": s} for a, b, s in findings], "layer2": l2}


def run_cases(db: Session, scenario_pid: int | None = None) -> dict:
    spec = load_expected()
    acc = {k: v for k, v in spec["accusations"].items() if not k.startswith("_")}
    lect = db.scalar(select(m.User).where(m.User.email == email("an")))
    student = db.scalar(select(m.User).where(m.User.email == email("qui")))
    if not (lect and student):
        raise RuntimeError("Cần phát lại kịch bản mẫu trước (tài khoản mẫu).")
    results = [run_case(db, c["id"], c, lect, student, acc) for c in spec["cases"]]
    scenario = []
    if scenario_pid:
        p = db.get(m.Project, scenario_pid)
        for q in spec["scenario_questions"]["items"]:
            t = p.start_date + timedelta(days=q["day"], hours=q["hour"]) if q["day"] is not None else None
            fs = [(_code_of(db, scenario_pid, f), f.risk_flag, f.severity) for f in _open_signals(db, scenario_pid, t)]
            scenario.append({"id": q["id"], "case": "S", "note": q["note"], "day": q["day"],
                             **_layer2(db, scenario_pid, t, q["code"], q["truth"], fs, acc)})
    l2 = [x for r in results for x in r["layer2"]] + scenario
    summary = {k: {g: sum(1 for x in l2 if x[f"{k}_grade"] == g) for g in ("đúng", "sai", "không kết luận")}
               for k in ("report_only", "egrs")}
    summary["false_alarms"] = [f"{x.get('id') or x['case']}/{x['code']}:{r}" for x in l2 for r in x["false_alarms"]]
    wrong = [x for x in l2 if x["report_accurate"] is False]
    right = [x for x in l2 if x["report_accurate"] is True]
    summary["false_reports_flagged"] = [sum(bool(x["flagged"]) for x in wrong), len(wrong)]
    summary["accurate_reports_flagged"] = [sum(bool(x["flagged"]) for x in right), len(right)]
    return {"layer1": {"passed": sum(r["passed"] for r in results), "total": sum(r["total"] for r in results),
                       "cases": results},
            "layer2": {"items": l2, "summary": summary}}


# ------------------------------------------------------------------ xuất kết quả
GRADE = {True: "có", False: "không", None: "—"}


def print_cases(r: dict, verbose: bool = False) -> None:
    l1 = r["layer1"]
    print(f"Lớp 1 – tính đúng: {l1['passed']}/{l1['total']}")
    for c in l1["cases"]:
        print(f"  {c['id']:4} {c['passed']}/{c['total']}  {c['title']}")
        for x in c["checks"]:
            if not x["pass"] or verbose:
                print(("     ok   " if x["pass"] else "     FAIL ") + f"{x['id']} | exp {x['expected']} | got {x['actual']}")
    s = r["layer2"]["summary"]
    print(f"Lớp 2 – chỉ đọc báo cáo: {s['report_only']} | EGRS: {s['egrs']}")
    print(f"  báo cáo sai có cảnh báo: {s['false_reports_flagged']}; báo cáo đúng bị cảnh báo: "
          f"{s['accurate_reports_flagged']}; cảnh báo nhầm: {s['false_alarms']}")
    for x in r["layer2"]["items"]:
        print(f"  {x.get('id') or x['case']:4} {x['code']:4} sự thật={GRADE[x['truth']]:5} báo cáo={x['report_only_grade']:15} "
              f"EGRS={x['egrs_grade']:15} cảnh báo={','.join(x['flagged']) or '-'}")


def write_outputs(r: dict, out_dir: Path | None = None, scenario: dict | None = None) -> list[str]:
    """Ghi kết quả danh mục (và, nếu có, kết quả E1–E11 của kịch bản) cho Chương 6 và Phụ lục G."""
    out_dir = out_dir or Path(__file__).resolve().parents[3] / "docs" / "minh-chung" / "data"
    out_dir.mkdir(parents=True, exist_ok=True)
    jp, mp = out_dir / "danh-muc-tinh-huong.json", out_dir / "danh-muc-tinh-huong.md"
    jp.write_text(json.dumps(r, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    written = []
    if scenario:
        sp = out_dir / "danh-gia-kich-ban.json"
        sp.write_text(json.dumps(scenario, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        written.append(str(sp))
    l1, l2 = r["layer1"], r["layer2"]
    s = l2["summary"]
    lines = ["# Danh mục tình huống – kết quả đánh giá hai lớp", "",
             "Sinh tự động bởi `python -m scripts.reseed_and_evaluate --cases`. Kỳ vọng: "
             "`backend/app/evaluation/cases_expected.json` (commit trước khi chạy).", "",
             f"## Lớp 1 – tính đúng: {l1['passed']}/{l1['total']} phép kiểm đạt", "",
             "| Mã | Nhóm | Tình huống | Đạt | Phát hiện đang mở |", "|---|---|---|---|---|"]
    for c in l1["cases"]:
        fs = ", ".join(f"{f['code']}:{f['rule']}" for f in c["findings"]) or "—"
        lines.append(f"| {c['id']} | {c['group']} | {c['title']} | {c['passed']}/{c['total']} | {fs} |")
    fails = [x for c in l1["cases"] for x in c["checks"] if not x["pass"]]
    if fails:
        lines += ["", "### Phép kiểm không đạt", "", "| Phép kiểm | Kỳ vọng | Thực tế |", "|---|---|---|"]
        lines += [f"| {x['id']} | `{x['expected']}` | `{x['actual']}` |" for x in fails]
    lines += ["", "## Lớp 2 – giá trị phương pháp (sơ bộ)", "",
              "Câu hỏi: đối tượng đã hoàn thành đúng yêu cầu (hoặc mục tiêu đã đạt) chưa? Hai cách đọc so với sự thật nền: "
              "*chỉ đọc báo cáo* (RS) và *EGRS* (OS + kết luận kiểm chứng; ngoài COMPLETED/SUPPORTED và REFUTED là không kết luận).", "",
              "| Cách đọc | Đúng | Sai | Không kết luận |", "|---|---|---|---|"]
    for k, name in (("report_only", "Chỉ đọc báo cáo"), ("egrs", "EGRS")):
        lines.append(f"| {name} | {s[k]['đúng']} | {s[k]['sai']} | {s[k]['không kết luận']} |")
    lines += ["", f"- Báo cáo sai có cảnh báo (warning/high): {s['false_reports_flagged'][0]}/{s['false_reports_flagged'][1]}",
              f"- Báo cáo đúng nhưng vẫn bị cảnh báo: {s['accurate_reports_flagged'][0]}/{s['accurate_reports_flagged'][1]}",
              f"- Cảnh báo nhầm (phát hiện khẳng định trái sự thật nền): {', '.join(s['false_alarms']) or 'không có'}", "",
              "| Mục | Đối tượng | Câu hỏi | Sự thật | Chỉ đọc báo cáo | EGRS | Cảnh báo |", "|---|---|---|---|---|---|---|"]
    for x in l2["items"]:
        lines.append(f"| {x.get('id') or x['case']} | {x['code']} | {x['question']} | {GRADE[x['truth']]} | "
                     f"{GRADE[x['report_only']]} ({x['report_only_grade']}) | {GRADE[x['egrs']]} ({x['egrs_grade']}) | "
                     f"{', '.join(x['flagged']) or '—'} |")
    mp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return [str(jp), str(mp)] + written
