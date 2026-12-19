"""C2 – trích kế hoạch từ đề cương (LLR-02.1–02.3).

Bản trích của LLM chỉ là đề xuất; nguyên mẫu dùng nó để đánh giá khả năng trích (nhóm E10), không tự lưu thành kế hoạch.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ... import models as m
from ...llm.base import get_llm


def extract(db: Session, project_id: int, text: str) -> dict:
    """Bản trích của LLM theo ngữ cảnh đề tài (thời gian, thành viên).

    Không gửi họ tên ra ngoài: LLM chỉ thấy nhãn theo thứ tự thành viên (“Sinh viên A”, “Sinh viên B”…), đề cương cũng
    ghi bằng nhãn; tài khoản thật được ghép lại ở đây."""
    proj = db.get(m.Project, project_id)
    users = db.scalars(select(m.User).join(m.ProjectMember, m.ProjectMember.user_id == m.User.id)
                       .where(m.ProjectMember.project_id == project_id, m.ProjectMember.role == "supervisee").order_by(m.User.id))
    members = [{"name": f"Sinh viên {chr(65 + i)}", "email": u.email} for i, u in enumerate(users)]
    return get_llm().extract_plan(text, {"start": proj.start_date, "end": proj.end_date, "members": members})
