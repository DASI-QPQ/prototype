"""Khi LLM không dùng được: luồng chính vẫn chạy, không có kết quả thay thế."""
import os
from datetime import timedelta

import pytest
from conftest import GV, SV_A, as_user

P = "/api/projects"


class FakeLLM:
    """LLM giả: ready=False thì mọi lời gọi báo dịch vụ lỗi."""
    name, model = "gia", "gia"

    def __init__(self, ready=True):
        self.ready = ready

    def status(self):
        return {"ready": self.ready, "error": None if self.ready else "mất kết nối"}

    def _go(self, out):
        from app.llm.base import LLMError

        if not self.ready:
            raise LLMError("mất kết nối", "api")
        return out

    def describe_artifact(self, *a):
        return self._go("mô tả")

    def classify_link(self, target, cand):
        return self._go({"decision": "none", "rationale": "", "confidence": 0.5})

    def interpret_signal(self, pkg):
        return self._go("diễn giải")


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    """Không khóa, không bản ghi, kể cả khi bộ kiểm thử chạy để ghi bản ghi (LLM_RECORD)."""
    from app.config import settings
    from app.llm.base import get_llm

    monkeypatch.setattr(get_llm(), "_recorded", {})
    monkeypatch.setattr(get_llm(), "_memo", {})
    for k, v in {"deepseek_api_key": "", "llm_record": None}.items():
        monkeypatch.setattr(settings, k, v)


@pytest.fixture
def use_llm(monkeypatch):
    from app.llm import base

    def use(llm):
        monkeypatch.setattr(base, "_provider", llm)
        return llm
    return use


def test_parse_reports_503_and_manual_claims_can_still_be_submitted(client, seeded):
    pid = seeded["pid"]
    text = "Đã viết xong phần mở đầu của tài liệu đặc tả API."
    r = client.post(f"{P}/{pid}/reports/parse", json={"content": text}, headers=as_user(SV_A))
    assert r.status_code == 503 and "LLM" in r.json()["detail"]
    assert client.get("/api/system").json()["llm_status"]["ready"] is False

    items = client.get(f"{P}/{pid}/plan-items", headers=as_user(SV_A)).json()
    assert any(i["code"] == "T5" for i in items)
    claims = [{"text": text, "atomic": [{"text": text, "claim_type": "progress", "reported_progress": "IN_PROGRESS", "target_code": "T5",
                                      "manual": True}]}]
    ok = client.post(f"{P}/{pid}/reports", json={"period": "Tự nhập", "content": text, "claims": claims}, headers=as_user(SV_A))
    assert ok.status_code == 200, ok.text
    links = [a["reports_on"] for r in client.get(f"{P}/{pid}/reports").json() if r["period"] == "Tự nhập" for c in r["claims"] for a in c["atomic"]]
    assert [(lk["method"], lk["prompt_version"]) for lk in links] == [("MANUAL", None)]  # nguồn gốc không ghi nhầm cho LLM
    rows = client.get(f"{P}/{pid}/states").json()["rows"]
    assert next(x for x in rows if x["code"] == "T5")["RS"]["progress"] == "IN_PROGRESS"


def test_manual_suggestion_run_tells_the_lecturer_it_stopped(client, seeded, use_llm):
    use_llm(FakeLLM(ready=False))
    r = client.post(f"{P}/{seeded['pid']}/links/propose", headers=as_user(GV)).json()
    assert (r["proposed"], r["stopped"], r["llm_status"]["ready"]) == (0, True, False)
    use_llm(FakeLLM())
    r = client.post(f"{P}/{seeded['pid']}/links/propose", headers=as_user(GV)).json()
    assert r["stopped"] is False


def test_evaluation_scores_other_groups_without_llm(client, seeded):
    """Trang Đánh giá không hỏng cả trang khi thiếu bản ghi: chỉ nhóm cần LLM không đạt."""
    r = client.get(f"{P}/{seeded['pid']}/evaluation")
    assert r.status_code == 200
    by = {s["id"]: s for s in r.json()["sections"]}
    assert by["E6"]["passed"] == 0 and by["E10"]["passed"] == 0 and by["E1"]["passed"] > 0


@pytest.mark.skipif(bool(os.environ.get("LLM_RECORD")), reason="đang ghi bản ghi: tệp của repo chưa có hoặc đã cũ")
def test_sample_proposal_matches_its_recording_on_later_days(seeded, monkeypatch):
    """Kịch bản phát lại từ mấy hôm trước: E10 vẫn dùng ngày của đề tài đã lưu nên bản ghi còn khớp."""
    from app import models as m
    from app.db import SessionLocal
    from app.evaluation.runner import _plan_extraction
    from app.llm.base import get_llm
    from app.seed import scenario

    monkeypatch.setattr(get_llm(), "_recorded", None)  # đọc lại bản ghi thật
    day = scenario.base_day()
    monkeypatch.setattr(scenario, "base_day", lambda: day + timedelta(days=9))
    with SessionLocal() as db:
        checks, _ = _plan_extraction(db, db.get(m.Project, seeded["pid"]))
    assert all(c["pass"] for c in checks), checks


def test_meeting_mention_is_proposed_without_classification(client, seeded, use_llm):
    """Nhận ra lời nhắc là quy tắc nên vẫn đề xuất; LLM lỗi thì chỉ ở mức “liên quan”."""
    use_llm(FakeLLM(ready=False))
    pid = seeded["pid"]
    start = client.get(f"{P}/{pid}").json()["start_date"]
    r = client.post(f"{P}/{pid}/uploads", headers=as_user(SV_A), json={
        "title": "hop_tuan_10.md", "type": "meeting_minutes", "occurred_at": start,
        "content": "# Họp tuần 10\n\nT6: nhóm đã trình bày giao diện demo.\n"})
    assert r.status_code == 200 and r.json()["pipeline"]["mentions"] == 1
    lk = next(x for x in client.get(f"{P}/{pid}/links").json()
              if x.get("rule_code") == "MN" and x["evidence"]["artifact"]["title"] == "hop_tuan_10.md")
    assert (lk["link_type"], lk["status"], lk["target"]["code"]) == ("relates_to", "PROPOSED", "T6")
    assert "chưa phân loại được" in lk["rationale"]
