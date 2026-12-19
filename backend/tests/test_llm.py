"""Lớp LLM: đếm token, thử lại, lỗi, trần lời gọi và bản ghi. Client giả, không gọi mạng."""
import json
import time
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import httpx
import pytest

from app.llm.base import LLMError

ART = ("notebook", "train.ipynb", "x", {})


@pytest.fixture
def ds_settings(monkeypatch, tmp_path):
    from app.config import settings
    from app.llm import prompted, recordings

    for k, v in {"deepseek_api_key": "khoa-thu", "deepseek_model": "deepseek-flash", "deepseek_base_url": "https://ds.test",
                 "llm_max_calls": 0, "llm_record": None}.items():
        monkeypatch.setattr(settings, k, v)
    monkeypatch.setattr(prompted, "BACKOFF_S", 0)
    monkeypatch.setattr(recordings, "DIR", tmp_path / "recordings")
    return settings


def _ds(replies, seen=None):
    """DeepSeekLLM với transport giả; replies: danh sách httpx.Response hoặc ngoại lệ, dùng lần lượt."""
    from app.llm.deepseek_llm import DeepSeekLLM

    queue = list(replies)

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        r = queue.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    return DeepSeekLLM(client=httpx.Client(transport=httpx.MockTransport(handler)))


def _ok(content, finish="stop", hit=60, miss=40, out=20):
    return httpx.Response(200, json={
        "choices": [{"index": 0, "finish_reason": finish, "message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": hit + miss, "prompt_cache_hit_tokens": hit, "prompt_cache_miss_tokens": miss,
                  "completion_tokens": out, "total_tokens": hit + miss + out}})


# ------------------------------------------------------------------ DeepSeek
def test_deepseek_success_counts_tokens_and_sends_json_mode(ds_settings):
    seen = []
    llm = _ds([_ok('{"text": "mô tả"}')], seen)
    assert llm.describe_artifact(*ART) == "mô tả"
    body = json.loads(seen[0].content)
    assert body["response_format"] == {"type": "json_object"} and body["thinking"] == {"type": "disabled"}
    assert "json" in body["messages"][0]["content"] + body["messages"][1]["content"]
    assert seen[0].headers["Authorization"] == "Bearer khoa-thu"
    u = llm.usage
    assert (u["calls"], u["ok"], u["failed"]) == (1, 1, 0)
    assert (u["prompt_cache_hit_tokens"], u["prompt_cache_miss_tokens"], u["completion_tokens"]) == (60, 40, 20)
    assert (u["input_tokens"], u["output_tokens"]) == (100, 20)
    assert llm.status() == {"ready": True, "error": None}


def test_transient_errors_and_bad_output_are_retried(ds_settings):
    llm = _ds([httpx.Response(503), _ok("   "), _ok('{"text": "mô tả"}')])
    assert llm.describe_artifact(*ART) == "mô tả"
    u = llm.usage
    assert (u["calls"], u["ok"], u["retries"], u["failed"]) == (3, 1, 2, 0)


@pytest.mark.parametrize("reply, kind, calls", [
    (_ok('{"text": "bị cắt'), "output", 3),                # JSON hỏng: thử lại rồi báo lỗi
    (_ok('{"khac": 1}'), "output", 3),                     # thiếu khóa bắt buộc
    (_ok('{"text": ""}'), "output", 3),                    # sai cấu trúc bên trong
    (_ok('{"text": "x"}', finish="length"), "output", 1),  # bị cắt: hỏi lại cùng trần token cũng vậy
    (httpx.Response(422), "output", 1),
    (httpx.Response(500), "api", 3),
    (httpx.Response(429), "api", 3),
    (httpx.ReadTimeout("chậm"), "api", 1),                 # đã chờ hết thời gian, không chờ thêm
    (httpx.Response(401), "config", 1),
    (httpx.Response(402), "config", 1),
    (httpx.Response(400, json={"error": {"message": "Model Not Exist"}}), "config", 1),
])
def test_failures_raise_instead_of_substituting_a_result(ds_settings, reply, kind, calls):
    llm = _ds([reply] * 3)
    with pytest.raises(LLMError) as e:
        llm.describe_artifact(*ART)
    assert e.value.kind == kind and e.value.unavailable == (kind != "output")
    assert "khoa-thu" not in str(e.value) and e.value.user_message
    assert (llm.usage["calls"], llm.usage["ok"], llm.usage["failed"]) == (calls, 0, 1)


def test_missing_key_never_calls_the_network(ds_settings, monkeypatch):
    monkeypatch.setattr(ds_settings, "deepseek_api_key", "")
    llm = _ds([])
    with pytest.raises(LLMError) as e:
        llm.describe_artifact(*ART)
    assert e.value.kind == "config" and llm.usage["calls"] == 0
    assert llm.status()["ready"] is False


def test_service_failure_opens_a_cooldown(ds_settings, monkeypatch):
    """Sau khi dịch vụ lỗi, các yêu cầu kế tiếp báo lỗi ngay thay vì lần lượt chờ; hết thời gian thì thử lại."""
    from app.llm import prompted

    llm = _ds([httpx.ReadTimeout("chậm"), _ok('{"text": "mô tả"}')])
    for title in ("a", "b", "c"):
        with pytest.raises(LLMError):
            llm.describe_artifact("code", title, "x", {})
    assert llm.usage["calls"] == 1 and llm.status()["ready"] is False
    t = prompted.time.monotonic()
    monkeypatch.setattr(prompted, "time", NS(monotonic=lambda: t + prompted.COOLDOWN_S + 1, sleep=lambda s: None))
    assert llm.status()["ready"] is True  # hết thời gian tạm nghỉ: giao diện không báo lỗi cũ nữa
    assert llm.describe_artifact("code", "a", "x", {}) == "mô tả"


def test_timeout_bounds_the_whole_call(ds_settings, monkeypatch):
    """API giữ kết nối bằng dòng trống: tổng thời gian vẫn không vượt LLM_TIMEOUT."""
    monkeypatch.setattr(ds_settings, "llm_timeout", 0.05)

    def drip():
        for _ in range(100):
            time.sleep(0.02)
            yield b"\n"
    llm = _ds([httpx.Response(200, content=drip())])
    with pytest.raises(LLMError) as e:
        llm.describe_artifact(*ART)
    assert e.value.kind == "api" and llm.usage["calls"] == 1


def test_outage_does_not_use_up_the_call_cap(ds_settings, monkeypatch):
    from app.llm import prompted

    monkeypatch.setattr(prompted, "COOLDOWN_S", 0)
    monkeypatch.setattr(ds_settings, "llm_max_calls", 1)
    llm = _ds([httpx.ReadTimeout("chậm")] * 3 + [_ok('{"text": "mô tả"}')])
    for title in "abc":
        with pytest.raises(LLMError):
            llm.describe_artifact("code", title, "x", {})
    assert llm.describe_artifact("code", "d", "x", {}) == "mô tả"


def test_request_with_repeatedly_bad_output_is_not_asked_forever(ds_settings):
    llm = _ds([_ok("{hỏng")] * 9)
    for _ in range(5):
        with pytest.raises(LLMError):
            llm.describe_artifact(*ART)
    assert llm.usage["calls"] == 9  # 3 vòng x 3 lần; vòng 4 và 5 không gọi nữa


def test_max_calls_cap(ds_settings, monkeypatch):
    monkeypatch.setattr(ds_settings, "llm_max_calls", 2)
    llm = _ds([_ok('{"text": "a"}'), _ok('{"text": "b"}')])
    assert [llm.describe_artifact("notebook", f"t{i}.ipynb", "x", {}) for i in range(2)] == ["a", "b"]
    with pytest.raises(LLMError) as e:
        llm.describe_artifact("notebook", "t2.ipynb", "x", {})
    assert e.value.kind == "cap" and llm.usage["calls"] == 2
    assert llm.status()["ready"] is False


def test_decompose_output_is_normalised(ds_settings):
    bad = {"claims": [{"text": "Đã xong T1.", "atomic": [
        {"text": "Đã xong T1", "claim_type": "lạ", "reported_progress": "XONG", "target_code": "  "}]}]}
    out = _ds([_ok(json.dumps(bad, ensure_ascii=False))]).decompose_report("Đã xong T1.", [{"code": "T1", "type": "task", "text": "Việc 1"}])
    assert out[0]["atomic"][0] == {"text": "Đã xong T1", "claim_type": "progress", "reported_progress": None, "target_code": None}


def test_recording_is_replayed_without_a_key(ds_settings, monkeypatch, tmp_path):
    from app.llm import recordings

    monkeypatch.setattr(ds_settings, "llm_record", str(tmp_path / "ghi.jsonl"))
    _ds([_ok('{"text": "mô tả"}')]).describe_artifact(*ART)
    recordings.DIR.mkdir()
    (tmp_path / "ghi.jsonl").rename(recordings.path_for("deepseek-flash"))
    monkeypatch.setattr(ds_settings, "llm_record", None)
    monkeypatch.setattr(ds_settings, "deepseek_api_key", None)
    llm = _ds([])
    assert llm.describe_artifact(*ART) == "mô tả"
    assert (llm.usage["calls"], llm.usage["recording_hits"]) == (0, 1)
    with pytest.raises(LLMError):  # nội dung khác: không có bản ghi, không có khóa
        llm.describe_artifact("notebook", "train.ipynb", "nội dung khác", {})


def test_answers_are_remembered_in_process(ds_settings):
    llm = _ds([_ok('{"text": "mô tả"}')])
    assert [llm.describe_artifact(*ART) for _ in range(2)] == ["mô tả"] * 2 and llm.usage["calls"] == 1


def test_remembered_answers_never_shift_dates(ds_settings):
    """Đề cương của người dùng có thể viết ngày theo cách khác (5/3/2027): đề tài bắt đầu ngày khác thì phải hỏi lại."""
    raw = {"goals": [], "milestones": [{"name": "A", "due": "2027-03-05", "goal_indexes": [], "source_quote": None}], "tasks": []}
    reply = lambda: _ok(json.dumps(raw))
    llm = _ds([reply(), reply()])
    dues = [llm.extract_plan("Giai đoạn A, hạn 5/3/2027", {"start": datetime(2026, 9, d, tzinfo=timezone.utc), "end": None,
                                                          "members": []})["spec"]["milestones"][0]["due"][:10] for d in (1, 15, 15)]
    assert dues == ["2027-03-05"] * 3 and (llm.usage["calls"], llm.usage["memo_hits"]) == (2, 1)


def test_callers_cannot_alter_the_recording(ds_settings):
    from app.llm import recordings

    rec = {"key": "k", "task": "decompose", "out": {"claims": [{"atomic": [{"text": "a"}]}]}}
    recordings.replay(rec, None)["claims"][0]["atomic"][0]["resolved_by"] = "bí danh"
    assert rec["out"] == {"claims": [{"atomic": [{"text": "a"}]}]}


def test_recorded_plan_follows_the_run_date(ds_settings, monkeypatch, tmp_path):
    """Đề cương mẫu có ngày tính từ hôm nay: bản ghi của ngày khác vẫn khớp và hạn được dời theo."""
    from app.llm import recordings

    def doc(d: int) -> str:
        return f"## Mục tiêu\n- Ứng dụng chạy được\n## Kế hoạch\n### Giai đoạn 1: Phân tích (hạn {d:02d}/03/2026)\n- Viết đặc tả\n"

    raw = {"goals": [{"description": "Ứng dụng chạy được", "source_quote": "- Ứng dụng chạy được"}],
           "milestones": [{"name": "Phân tích", "due": "2026-03-10", "goal_indexes": [0],
                           "source_quote": "### Giai đoạn 1: Phân tích (hạn 10/03/2026)"}],
           "tasks": [{"title": "Viết đặc tả", "milestone_index": 0, "assignee_name": None, "due": None,
                      "depends_on_indexes": [], "criteria": [], "source_quote": "- Viết đặc tả"}]}
    ctx = lambda d: {"start": datetime(2026, 3, d, tzinfo=timezone.utc), "end": datetime(2026, 5, d, tzinfo=timezone.utc), "members": []}
    monkeypatch.setattr(ds_settings, "llm_record", str(tmp_path / "ghi.jsonl"))
    _ds([_ok(json.dumps(raw, ensure_ascii=False))]).extract_plan(doc(10), ctx(1))
    recordings.DIR.mkdir()
    (tmp_path / "ghi.jsonl").rename(recordings.path_for("deepseek-flash"))
    monkeypatch.setattr(ds_settings, "llm_record", None)

    out = _ds([]).extract_plan(doc(14), ctx(5))  # cả đề tài lùi 4 ngày
    assert out["spec"]["milestones"][0]["due"][:10] == "2026-03-14"
    assert "14/03/2026" in out["spans"]["M1"]["text"]
