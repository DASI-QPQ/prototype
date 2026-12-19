"""Kiểm thử lõi State Builder (C7) bằng tình huống minh họa của mô hình khái niệm (D3 §7.5).

Kỳ vọng lấy nguyên văn từ Bảng 7.8 (State Snapshot tại t2) và Bảng 7.10 (sau khi có e3 tại t3).
"""
from datetime import datetime, timedelta, timezone

from app.components.state_rules import (
    ClaimFact, LinkFact, PlanView, VerifFact, compare, compute_states, discrepancies,
)

D0 = datetime(2026, 9, 1, tzinfo=timezone.utc)
d = D0 + timedelta(days=20)        # hạn M1
t1, t2, t3 = D0 + timedelta(days=10), D0 + timedelta(days=21), D0 + timedelta(days=25)

PLAN = PlanView.from_json({
    "project": {"id": 1, "title": "P", "start": D0.isoformat(), "end": (D0 + timedelta(days=90)).isoformat()},
    "goals": [{"id": 1, "code": "G1", "description": "g"}],
    "milestones": [{"id": 1, "code": "M1", "name": "Chuẩn bị dữ liệu", "due": d.isoformat(), "start": None, "goal_ids": [1]}],
    "tasks": [
        {"id": 1, "code": "T1", "title": "Cài đặt mô-đun tiền xử lý", "milestone_id": 1, "due": None, "start": None},
        {"id": 2, "code": "T2", "title": "Thu thập và gán nhãn dữ liệu", "milestone_id": 1, "due": None, "start": None},
    ],
    "criteria": [
        {"id": 1, "code": "AC1", "description": "có hàm clean_text", "task_id": 1},
        {"id": 2, "code": "AC2", "description": "kiểm thử đơn vị chạy qua", "task_id": 1},
        {"id": 3, "code": "AC3", "description": ">= 1000 mẫu", "task_id": 2},
    ],
}, version_no=1)

CLAIMS = [
    ClaimFact(1, 1, t1, ("criterion", 1), "COMPLETED"),  # c1 reports_on AC1
    ClaimFact(2, 1, t1, ("criterion", 2), "COMPLETED"),  # c2 reports_on AC2
]
LINKS_T2 = [
    LinkFact(1, "satisfies", 1, ("criterion", 1), t1),  # e1 satisfies AC1
    LinkFact(2, "satisfies", 2, ("criterion", 3), t1),  # e2 satisfies AC3
]
VERIFS_T2 = [
    VerifFact(1, 1, "SUPPORTED", None, t1),
    VerifFact(2, 2, "INSUFFICIENT", "NO_EVIDENCE", t1),
]


def row(states, key):
    s = states[key]
    return (s["ES"].progress, s["RS"].progress, s["OS"].progress, s["OS"].verification)


def test_snapshot_t2_matches_table_7_8():
    st = compute_states(PLAN, t2, CLAIMS, LINKS_T2, VERIFS_T2)
    assert row(st, ("criterion", 1)) == ("COMPLETED", "COMPLETED", "COMPLETED", "SUPPORTED")
    assert row(st, ("criterion", 2)) == ("COMPLETED", "COMPLETED", "UNKNOWN", "INSUFFICIENT")
    assert row(st, ("criterion", 3)) == ("COMPLETED", "UNKNOWN", "COMPLETED", "SUPPORTED")
    assert row(st, ("task", 1)) == ("COMPLETED", "COMPLETED", "IN_PROGRESS", "INSUFFICIENT")
    assert row(st, ("task", 2)) == ("COMPLETED", "UNKNOWN", "COMPLETED", "SUPPORTED")
    assert row(st, ("milestone", 1)) == ("COMPLETED", "IN_PROGRESS", "IN_PROGRESS", "INSUFFICIENT")
    # Bảng 7.9
    dis = discrepancies(st)
    assert [dis[(("task", 1), p)] for p in ("ES-RS", "ES-OS", "RS-OS")] == ["CONSISTENT", "BEHIND", "BEHIND"]
    assert [dis[(("task", 2), p)] for p in ("ES-RS", "ES-OS", "RS-OS")] == ["UNDETERMINED", "CONSISTENT", "UNDETERMINED"]
    assert [dis[(("milestone", 1), p)] for p in ("ES-RS", "ES-OS", "RS-OS")] == ["BEHIND", "BEHIND", "CONSISTENT"]
    assert st[("task", 1)]["OS"].reason == "PARTIAL_SUPPORT"


def test_snapshot_t3_matches_table_7_10():
    links = LINKS_T2 + [LinkFact(3, "satisfies", 3, ("criterion", 2), t3)]
    verifs = VERIFS_T2 + [VerifFact(3, 2, "SUPPORTED", None, t3)]
    st = compute_states(PLAN, t3, CLAIMS, links, verifs)
    assert row(st, ("criterion", 2)) == ("COMPLETED", "COMPLETED", "COMPLETED", "SUPPORTED")
    assert row(st, ("task", 1)) == ("COMPLETED", "COMPLETED", "COMPLETED", "SUPPORTED")
    assert row(st, ("task", 2)) == ("COMPLETED", "UNKNOWN", "COMPLETED", "SUPPORTED")
    assert row(st, ("milestone", 1)) == ("COMPLETED", "IN_PROGRESS", "COMPLETED", "SUPPORTED")
    assert discrepancies(st)[(("milestone", 1), "RS-OS")] == "AHEAD"  # DR3


def test_state_at_past_time_ignores_later_facts():
    """Trạng thái tại t chỉ dùng thông tin có không muộn hơn t (D3 Bảng 7.4)."""
    links = LINKS_T2 + [LinkFact(3, "satisfies", 3, ("criterion", 2), t3)]
    st = compute_states(PLAN, t2, CLAIMS, links, VERIFS_T2)
    assert row(st, ("task", 1))[2] == "IN_PROGRESS"


def test_principle_1_missing_evidence_is_unknown_not_not_started():
    st = compute_states(PLAN, t2, [], [], [])
    assert st[("task", 1)]["OS"].progress == "UNKNOWN"
    assert st[("task", 1)]["OS"].verification == "INSUFFICIENT"
    assert st[("task", 1)]["RS"].progress == "UNKNOWN"


def test_conflicting_and_refuted():
    links = [LinkFact(1, "satisfies", 1, ("criterion", 3), t1), LinkFact(2, "violates", 2, ("criterion", 3), t1),
             LinkFact(3, "violates", 3, ("criterion", 1), t1)]
    st = compute_states(PLAN, t2, [], links, [])
    assert row(st, ("criterion", 3))[2:] == ("UNKNOWN", "CONFLICTING")
    assert row(st, ("criterion", 1))[2:] == ("IN_PROGRESS", "REFUTED")
    assert st[("task", 1)]["OS"].verification == "REFUTED"  # VG2
    assert st[("milestone", 1)]["OS"].verification == "CONFLICTING"  # VG1


def test_cr3_relates_to_gives_in_progress():
    links = [LinkFact(9, "relates_to", 9, ("task", 1), t1)]
    st = compute_states(PLAN, t2, [], links, [])
    assert st[("task", 1)]["OS"].progress == "IN_PROGRESS"
    assert "CR3" in st[("task", 1)]["OS"].rule


def test_es_before_start_and_rs5():
    early = D0 - timedelta(days=1)
    st = compute_states(PLAN, early, [], [], [])
    assert st[("task", 1)]["ES"].progress == "NOT_STARTED"
    claims = [ClaimFact(1, 1, t1, ("task", 2), "COMPLETED"), ClaimFact(2, 1, t1, ("task", 2), "IN_PROGRESS")]
    st = compute_states(PLAN, t2, claims, [], [])
    assert st[("task", 2)]["RS"].progress == "IN_PROGRESS" and st[("task", 2)]["RS"].rule.startswith("RS5")


def test_compare():
    assert compare("COMPLETED", "IN_PROGRESS") == "BEHIND"
    assert compare("IN_PROGRESS", "COMPLETED") == "AHEAD"
    assert compare("UNKNOWN", "COMPLETED") == "UNDETERMINED"


# ------------------------------------------------------------------ GA1–GA2: hoàn thành công việc ≠ đạt mục tiêu
LINKS_T3 = LINKS_T2 + [LinkFact(3, "satisfies", 3, ("criterion", 2), t3)]
VERIFS_T3 = VERIFS_T2 + [VerifFact(3, 2, "SUPPORTED", None, t3)]


def test_ga2_goal_without_criterion_is_not_completed_by_tasks_alone():
    """M1 (mốc duy nhất của G1) đã COMPLETED, SUPPORTED nhưng G1 chưa có thước đo mục tiêu."""
    st = compute_states(PLAN, t3, CLAIMS, LINKS_T3, VERIFS_T3)
    assert row(st, ("milestone", 1))[2:] == ("COMPLETED", "SUPPORTED")
    g = st[("goal", 1)]["OS"]
    assert (g.progress, g.verification, g.reason) == ("IN_PROGRESS", "INSUFFICIENT", "GOAL_NOT_ASSESSED")
    assert g.rule.startswith("GA2")
    assert (st[("project", 1)]["OS"].progress, st[("project", 1)]["OS"].reason) == ("IN_PROGRESS", "GOAL_NOT_ASSESSED")
    assert st[("goal", 1)]["ES"].progress == "COMPLETED"  # ES vẫn tổng hợp từ Milestone (ES6)


def _plan_with_goal_criterion():
    spec = {
        "project": {"id": 1, "title": "P", "start": D0.isoformat(), "end": (D0 + timedelta(days=90)).isoformat()},
        "goals": [{"id": 1, "code": "G1", "description": "accuracy ≥ 0.85"}],
        "milestones": [{"id": 1, "code": "M1", "name": "m", "due": d.isoformat(), "start": None, "goal_ids": [1]}],
        "tasks": [{"id": 1, "code": "T1", "title": "t", "milestone_id": 1, "due": None, "start": None}],
        "criteria": [{"id": 1, "code": "AC1", "description": "có mã huấn luyện", "task_id": 1},
                     {"id": 9, "code": "AC9", "description": "accuracy ≥ 0.85", "goal_id": 1}],
    }
    return PlanView.from_json(spec, version_no=1)


def test_ga1_goal_criterion_refuted_keeps_goal_not_completed():
    plan = _plan_with_goal_criterion()
    links = [LinkFact(1, "satisfies", 1, ("criterion", 1), t1), LinkFact(2, "violates", 2, ("criterion", 9), t1)]
    st = compute_states(plan, t2, [], links, [])
    assert row(st, ("task", 1))[2:] == ("COMPLETED", "SUPPORTED")
    assert row(st, ("criterion", 9)) == ("COMPLETED", "UNKNOWN", "IN_PROGRESS", "REFUTED")
    g = st[("goal", 1)]["OS"]
    assert (g.progress, g.verification) == ("IN_PROGRESS", "REFUTED") and g.rule.startswith("GA1")
    assert st[("goal", 1)]["RS"].progress == "UNKNOWN"  # RS của Goal chỉ tổng hợp từ Milestone


def test_ga1_goal_completed_only_when_goal_criterion_supported():
    plan = _plan_with_goal_criterion()
    links = [LinkFact(1, "satisfies", 1, ("criterion", 1), t1), LinkFact(2, "satisfies", 2, ("criterion", 9), t1)]
    st = compute_states(plan, t2, [], links, [])
    assert row(st, ("goal", 1))[2:] == ("COMPLETED", "SUPPORTED")
    assert plan.parents(("criterion", 9)) == [("goal", 1)]  # tăng dần: thay đổi ở AC9 lan lên G1
