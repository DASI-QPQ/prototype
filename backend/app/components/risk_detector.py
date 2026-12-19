"""C9 – Risk Detector (D4 Chương 5).

Đối chiếu tín hiệu của C8 với RiskPolicy – bảng quyết định theo cấu trúc DMN, chính sách Collect, quy tắc MR1–MR17 – và
quản lý vòng đời của phát hiện: cặp ⟨đối tượng, cờ rủi ro⟩ nào mới khớp, nào đổi căn cứ, nào không còn khớp.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from .provenance import Run

RISK_POLICY = {
    "version": "mr-v2",
    "hit_policy": "COLLECT",
    "inputs": ["rs", "os", "es", "ver", "reason", "es_rs", "es_os", "rs_os", "overdue", "recheck", "stale_work",
               "due_soon_open", "activity_spike", "blocked_dep"],
    "rules": [
        {"code": "MR1", "when": {"rs": ["COMPLETED"], "ver": ["SUPPORTED"]}, "objects": ["task", "milestone"],
         "severity": "info", "title": "Báo cáo có căn cứ", "suggested_action": "Xem xét nghiệm thu", "source": "DR1, R-01"},
        {"code": "MR2", "when": {"rs": ["COMPLETED"], "ver": ["INSUFFICIENT"], "reason": ["NO_EVIDENCE"]},
         "objects": ["task", "milestone"], "severity": "warning", "title": "Chưa có căn cứ hoàn thành",
         "suggested_action": "Yêu cầu sinh viên bổ sung bằng chứng", "source": "DR4, R-02, LLR-08.2"},
        {"code": "MR3", "when": {"rs": ["COMPLETED"], "ver": ["INSUFFICIENT"], "reason": ["PARTIAL_SUPPORT"]},
         "objects": ["task", "milestone"], "severity": "warning", "title": "Mới có căn cứ một phần cho nhận định hoàn thành",
         "suggested_action": "Yêu cầu bổ sung bằng chứng cho đúng các phần còn thiếu", "source": "DR5, R-02, LLR-08.3"},
        {"code": "MR4", "when": {"rs": ["COMPLETED"], "ver": ["REFUTED"]}, "objects": ["task", "milestone"],
         "severity": "high", "title": "Nhận định bị bằng chứng phản bác",
         "suggested_action": "Trao đổi với sinh viên về sai lệch giữa báo cáo và bằng chứng", "source": "DR2, R-03"},
        {"code": "MR5", "when": {"ver": ["CONFLICTING"]}, "objects": ["task", "milestone"], "severity": "high",
         "title": "Bằng chứng mâu thuẫn nhau", "suggested_action": "Xác minh các nguồn; hệ thống không tự chọn một bên",
         "source": "DR6, R-04"},
        {"code": "MR6", "when": {"rs": ["IN_PROGRESS"], "ver": ["INSUFFICIENT"]}, "objects": ["task"],
         "severity": "info", "title": "Chưa xác định được mức tiến triển", "suggested_action": "Rà soát tiến độ nếu cần",
         "source": "R-05"},
        {"code": "MR7", "when": {"rs_os": ["AHEAD"]}, "objects": ["task", "milestone"], "severity": "info",
         "title": "Có tiến triển chưa được báo cáo", "suggested_action": "Gợi ý sinh viên cập nhật ở Report kế tiếp",
         "source": "DR3"},
        {"code": "MR7", "when": {"rs": ["UNKNOWN"], "os": ["IN_PROGRESS", "COMPLETED"]}, "objects": ["task"],
         "severity": "info", "title": "Có tiến triển chưa được báo cáo",
         "suggested_action": "Gợi ý sinh viên cập nhật ở Report kế tiếp", "source": "DR3"},
        {"code": "MR8", "when": {"es_os": ["BEHIND"]}, "objects": ["task", "milestone"], "severity": "warning",
         "title": "Chậm tiến độ có căn cứ", "suggested_action": "Trao đổi về nguyên nhân và điều chỉnh kế hoạch",
         "source": "DR8, LLR-08.1"},
        {"code": "MR9", "when": {"es_rs": ["BEHIND"], "rs_os": ["CONSISTENT"]}, "objects": ["task", "milestone"],
         "severity": "warning", "title": "Chậm tiến độ theo chính báo cáo", "suggested_action": "Trao đổi về kế hoạch",
         "source": "DR9"},
        {"code": "MR10", "when": {"es_os": ["UNDETERMINED"], "overdue": [True]}, "objects": ["task", "milestone"],
         "severity": "warning", "title": "Quá hạn nhưng chưa có căn cứ",
         "suggested_action": "Xem xét; không coi là chậm tiến độ khi chưa có căn cứ", "source": "DR10"},
        {"code": "MR11", "when": {"recheck": [True]}, "objects": ["task"], "severity": "warning",
         "title": "Bằng chứng thuộc phiên bản cũ", "suggested_action": "Trích lại bằng chứng ở phiên bản mới và kiểm chứng lại",
         "source": "DR7"},
        {"code": "MR12", "when": {"stale_work": [True]}, "objects": ["task"], "severity": "warning",
         "title": "Công việc lâu không có bằng chứng mới", "suggested_action": "Rà soát tiến độ",
         "source": "E7, LLR-08.4"},
        {"code": "MR13", "when": {"due_soon_open": [True]}, "objects": ["milestone"], "severity": "info",
         "title": "Mốc sắp đến hạn còn công việc chưa có căn cứ hoàn thành", "suggested_action": "Nhắc trước hạn",
         "source": "E7"},
        {"code": "MR14", "when": {"activity_spike": [True]}, "objects": ["project"], "severity": "warning",
         "title": "Hoạt động kho mã tăng nhưng tiến độ có căn cứ không đổi trong kỳ",
         "suggested_action": "Rà soát hoạt động có thực sự phục vụ mục tiêu", "source": "LLR-08.6 (bổ sung)"},
        {"code": "MR15", "when": {"blocked_dep": [True]}, "objects": ["task"], "severity": "warning",
         "title": "Phụ thuộc vào công việc chưa hoàn thành trong khi mốc đã quá hạn",
         "suggested_action": "Xem lại thứ tự thực hiện hoặc điều chỉnh kế hoạch", "source": "LLR-08.5 (bổ sung)"},
        # GA1/GA2: hoàn thành công việc chưa đồng nghĩa với đạt mục tiêu (góp ý GVHD 12/2026)
        {"code": "MR16", "when": {"es": ["COMPLETED"], "reason": ["GOAL_NOT_ASSESSED"]}, "objects": ["goal"],
         "severity": "info", "title": "Kế hoạch của mục tiêu đã hoàn thành nhưng chưa có thước đo mức đạt mục tiêu",
         "suggested_action": "Giảng viên đánh giá mức đạt mục tiêu hoặc bổ sung tiêu chí cấp mục tiêu",
         "source": "GA2 (bổ sung)"},
        {"code": "MR17", "when": {"es": ["COMPLETED"], "ver": ["REFUTED"]}, "objects": ["goal"],
         "severity": "warning", "title": "Bằng chứng cho thấy mục tiêu chưa đạt dù đã đến hạn",
         "suggested_action": "Trao đổi về mức đạt mục tiêu và điều chỉnh kế hoạch", "source": "GA1 (bổ sung)"},
    ],
}


def active_policy(db: Session) -> m.RiskPolicy:
    rs = db.scalar(select(m.RiskPolicy).where(m.RiskPolicy.kind == "monitoring", m.RiskPolicy.active.is_(True))
                   .order_by(m.RiskPolicy.id.desc()).limit(1))
    if rs and rs.version != RISK_POLICY["version"]:  # bộ quy tắc trong mã mới hơn: giữ bản cũ làm lịch sử
        rs.active = False
        rs = None
    if not rs:
        rs = m.RiskPolicy(kind="monitoring", version=RISK_POLICY["version"], content=RISK_POLICY, active=True)
        db.add(rs)
        db.flush()
    return rs


def detect_risks(key: tuple, sig: dict, policy: dict) -> list[dict]:
    """C9: mọi quy tắc của RiskPolicy khớp với tín hiệu (chính sách Collect)."""
    return [rule for rule in policy["rules"]
            if key[0] in rule["objects"] and all(sig.get(k) in vals for k, vals in rule["when"].items())]


def detect(db: Session, project_id: int, st: dict, signals: dict, analyzer: Run, t) -> tuple[Run, dict, list, int]:
    """Chạy C9 trên tín hiệu của C8.

    -> (lần chạy, chính sách, [(đối tượng, quy tắc, basis_key) cần nêu phát hiện mới], số phát hiện được khép)"""
    policy = active_policy(db).content
    run = Run(db, project_id, "C9", "detect_risks", plan=policy["version"])
    run.informed_by(analyzer)
    fired = {key: rules for key, x in signals.items() if (rules := detect_risks(key, x["sig"], policy))}

    # vòng đời phát hiện
    open_f = {(f.object_type, f.object_id, f.risk_flag): f for f in
              db.scalars(select(m.SignalRecord).where(m.SignalRecord.project_id == project_id, m.SignalRecord.resolved_at.is_(None)))}
    new, resolved_ids = [], []  # new: (đối tượng, quy tắc, basis_key) chưa có phát hiện đang mở cùng căn cứ
    seen = set()
    for key, rules in fired.items():
        for rule in rules:
            fk = (key[0], key[1], rule["code"])
            if fk in seen:
                continue
            seen.add(fk)
            basis = f"{rule['code']}:{key[0]}:{key[1]}:" + ":".join(str(st[(key[0], key[1], p)].id) for p in ("ES", "RS", "OS"))
            old = open_f.pop(fk, None)
            if old and old.basis_key == basis:
                continue
            if old:  # cùng quy tắc nhưng State đã đổi: khép bản cũ, nêu lại với căn cứ mới
                old.resolved_at = t
                resolved_ids.append(old.id)
            new.append((key, rule, basis))
    for f in open_f.values():  # quy tắc không còn khớp
        f.resolved_at = t
        resolved_ids.append(f.id)
    run.finish(matched=len(seen), new=len(new), resolved=len(resolved_ids))
    return run, policy, new, len(resolved_ids)
