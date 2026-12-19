"""Lớp gọi LLM: prompt của năm tác vụ, schema JSON, kiểm tra cấu trúc đầu ra, đếm lời gọi. Lớp con chỉ cài
`_call(prompt, schema, max_tokens, task) -> dict`; lời gọi không dùng được thì ném LLMError.

Thứ tự lấy kết quả: bản ghi trong repo (dữ liệu mẫu) -> kết quả đã có trong tiến trình -> gọi API. Cấu hình:
  - LLM_MAX_CALLS: trần số lời gọi thật trong một tiến trình; vượt trần thì ném LLMError. 0 = không giới hạn.
  - LLM_RECORD: tệp .jsonl nhận bản ghi của mọi kết quả lấy được (dùng bởi scripts/record_llm.py).
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import date, datetime
from pathlib import Path

from ..config import settings
from . import recordings
from .base import LLMError

log = logging.getLogger("egrs.llm")

SYSTEM = (
    "Bạn là thành phần hỗ trợ của một hệ thống giám sát đề tài nghiên cứu sinh viên dựa trên bằng chứng. "
    "Chỉ dùng nội dung được cung cấp trong yêu cầu; không dùng hiểu biết riêng làm căn cứ. "
    "Khi nội dung chưa rõ, chọn phương án thận trọng (không liên kết / chưa đủ bằng chứng) thay vì suy đoán. "
    "Trả lời bằng tiếng Việt."
)

TASKS = ("decompose", "describe", "classify_link", "interpret", "extract_plan")
ATTEMPTS = 3       # lần gọi tối đa cho một yêu cầu khi lỗi tạm thời hoặc đầu ra hỏng
BAD_LIMIT = 3      # số vòng hỏng liên tiếp của cùng một yêu cầu trước khi thôi hỏi trong tiến trình này
COOLDOWN_S = 60.0  # sau lỗi dịch vụ, báo lỗi ngay trong khoảng này thay vì để từng lời gọi chờ hết thời gian
BACKOFF_S = 1.0
_META_SKIP = ("author_email", "author_unmapped", "uploader_role", "weak_provenance", "note")  # không giúp tìm kiếm, có dữ liệu cá nhân

DECOMPOSE_SCHEMA = {
    "type": "object",
    "properties": {"claims": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "atomic": {"type": "array", "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "claim_type": {"type": "string", "enum": ["progress", "result"]},
                    "reported_progress": {"type": ["string", "null"],
                                          "enum": ["NOT_STARTED", "IN_PROGRESS", "COMPLETED", None]},
                    "target_code": {"type": ["string", "null"]},
                },
                "required": ["text", "claim_type", "reported_progress", "target_code"],
                "additionalProperties": False,
            }},
        },
        "required": ["text", "atomic"],
        "additionalProperties": False,
    }}},
    "required": ["claims"],
    "additionalProperties": False,
}

DECISIONS = ["satisfies", "violates", "supports", "refutes", "relates_to", "none"]
CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": DECISIONS},
        "rationale": {"type": "string"},
        "confidence": {"type": "number"},
    },
    "required": ["decision", "rationale", "confidence"],
    "additionalProperties": False,
}

TEXT_SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"],
    "additionalProperties": False,
}

_QUOTE = {"type": ["string", "null"], "description": "Trích nguyên văn ngắn từ đề cương làm căn cứ"}
PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "goals": {"type": "array", "items": {
            "type": "object",
            "properties": {"description": {"type": "string"}, "source_quote": _QUOTE},
            "required": ["description", "source_quote"], "additionalProperties": False}},
        "milestones": {"type": "array", "items": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "due": {"type": ["string", "null"]},
                           "goal_indexes": {"type": "array", "items": {"type": "integer"}}, "source_quote": _QUOTE},
            "required": ["name", "due", "goal_indexes", "source_quote"], "additionalProperties": False}},
        "tasks": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "title": {"type": "string"}, "milestone_index": {"type": ["integer", "null"]},
                "assignee_name": {"type": ["string", "null"]}, "due": {"type": ["string", "null"]},
                "depends_on_indexes": {"type": "array", "items": {"type": "integer"}},
                "criteria": {"type": "array", "items": {
                    "type": "object",
                    "properties": {"description": {"type": "string"}, "source_quote": _QUOTE},
                    "required": ["description", "source_quote"], "additionalProperties": False}},
                "source_quote": _QUOTE},
            "required": ["title", "milestone_index", "assignee_name", "due", "depends_on_indexes", "criteria", "source_quote"],
            "additionalProperties": False}},
    },
    "required": ["goals", "milestones", "tasks"],
    "additionalProperties": False,
}


def new_usage() -> dict:
    """Bộ đếm lời gọi và token."""
    return {"calls": 0, "ok": 0, "failed": 0, "retries": 0, "refusals": 0, "api_errors": 0, "json_errors": 0,
            "truncated": 0, "input_tokens": 0, "output_tokens": 0,
            "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 0, "completion_tokens": 0,
            "prompt_chars": 0, "recording_hits": 0, "memo_hits": 0, "by_task": {}, "failed_by_task": {}}


class PromptedLLM:
    """Lớp cơ sở; `model` là tên mô hình dùng trong khóa bản ghi và cache."""

    model: str = ""
    name: str = "prompted"

    def __init__(self):
        self.usage = new_usage()
        self._lock = threading.Lock()
        self._bad: dict[str, int] = {}       # khóa yêu cầu -> số vòng liên tiếp cho đầu ra hỏng
        self._down: LLMError | None = None   # lỗi dịch vụ gần nhất, xóa khi có lời gọi thành công
        self._down_until = 0.0
        self._recorded: dict[str, dict] | None = None
        self._memo: dict[str, dict] = {}     # bước đề xuất liên kết hỏi lại các cặp “không liên quan” mỗi khi có sản phẩm mới

    # ---------------------------------------------------------------- lớp con cài
    def _call(self, prompt: str, schema: dict, max_tokens: int = 4000, task: str = "other") -> dict:
        raise NotImplementedError

    def has_credentials(self) -> bool:
        raise NotImplementedError

    def request_chars(self, prompt: str, schema: dict, task: str) -> int:
        """Cỡ yêu cầu (ký tự) để ước tính token khi chạy thử."""
        return len(prompt) + len(SYSTEM)

    def status(self) -> dict:
        """Lỗi mạng chỉ tính trong thời gian tạm nghỉ; lỗi khóa giữ tới khi có lời gọi thành công."""
        down = self._down
        if not self.has_credentials():
            err = LLMError("", "config")
        elif self._capped():
            err = LLMError("", "cap")
        else:
            err = down if down and (down.kind == "config" or time.monotonic() < self._down_until) else None
        return {"ready": err is None, "error": err.user_message if err else None}

    # ---------------------------------------------------------------- đếm
    def _capped(self) -> bool:
        """Không tính lời gọi lỗi dịch vụ: thử lại khi mất mạng không được làm cạn trần."""
        return 0 < (settings.llm_max_calls or 0) <= self.usage["calls"] - self.usage["api_errors"]

    def _tally(self, task: str) -> None:
        """Tính một lời gọi thật; ném LLMError khi đã chạm trần."""
        with self._lock:
            u = self.usage
            if self._capped():
                raise LLMError(f"Đã chạm trần LLM_MAX_CALLS={settings.llm_max_calls}", "cap")
            u["calls"] += 1
            u["by_task"][task] = u["by_task"].get(task, 0) + 1

    # ---------------------------------------------------------------- bản ghi
    def _recording(self, key: str) -> dict | None:
        if self._recorded is None:
            self._recorded = recordings.load_file(recordings.path_for(self.model))
        return self._recorded.get(key)

    # ---------------------------------------------------------------- cổng chung trước mọi lời gọi
    def _ask(self, prompt: str, schema: dict, max_tokens: int, task: str, check=None, anchor: date | None = None) -> dict:
        """check(out) -> out đã chuẩn hóa | None: kiểm tra cấu trúc bên trong (chế độ JSON không ràng buộc schema).
        Đầu ra không qua kiểm tra bị coi như JSON hỏng: không lưu, thử lại rồi ném LLMError."""
        key = recordings.make_key(self.model, SYSTEM, prompt, schema, anchor)
        rec = self._recording(key)
        if rec is not None:
            self.usage["recording_hits"] += 1
        else:
            # nhớ theo khóa của đúng lời nhắc: người dùng có thể viết ngày theo cách mà khóa quy đổi không nhận ra
            exact = recordings.make_key(self.model, SYSTEM, prompt, schema) if anchor else key
            rec = self._memo.get(exact)
            if rec is not None:
                self.usage["memo_hits"] += 1
            else:
                out = self._live(key, prompt, schema, max_tokens, task, check)
                rec = self._memo[exact] = recordings.record(self.model, key, task, prompt, out, anchor)
        if settings.llm_record:
            recordings.append(Path(settings.llm_record), rec)
        return recordings.replay(rec, anchor)

    def _live(self, key: str, prompt: str, schema: dict, max_tokens: int, task: str, check) -> dict:
        try:
            if not self.has_credentials():
                raise LLMError(f"chưa có khóa API cho {self.name}", "config")
            down = self._down  # luồng khác có thể xóa giữa chừng
            if down is not None and time.monotonic() < self._down_until:
                raise LLMError(f"dịch vụ vừa lỗi: {down}", down.kind)
            if self._bad.get(key, 0) >= BAD_LIMIT:
                raise LLMError(f"yêu cầu này đã hỏng {BAD_LIMIT} vòng, không hỏi lại", "output")
            return self._attempt(key, prompt, schema, max_tokens, task, check)
        except LLMError as e:
            u = self.usage
            u["failed"] += 1
            u["failed_by_task"][task] = u["failed_by_task"].get(task, 0) + 1
            log.warning("LLM %s lỗi (%s): %s", task, e.kind, e)
            raise

    def _attempt(self, key: str, prompt: str, schema: dict, max_tokens: int, task: str, check) -> dict:
        n = 0
        while True:
            n += 1
            try:
                out = self._call(prompt, schema, max_tokens, task=task)
                if check is not None and (out := check(out)) is None:
                    self.usage["json_errors"] += 1
                    raise LLMError("đầu ra sai cấu trúc", "output")
            except LLMError as e:
                if e.retry and n < ATTEMPTS:
                    self.usage["retries"] += 1
                    time.sleep(BACKOFF_S * n)
                    continue
                if e.kind in ("api", "config"):
                    self._down, self._down_until = e, time.monotonic() + COOLDOWN_S
                elif e.kind in ("output", "refusal"):
                    self._bad[key] = self._bad.get(key, 0) + 1
                raise
            self.usage["ok"] += 1
            self._down = None
            self._bad.pop(key, None)
            return out

    # ---------------------------------------------------------------- năm tác vụ
    def decompose_report(self, report_text: str, plan_items: list[dict]) -> list[dict]:
        items = "\n".join(f"- {p['code']} ({p['type']}{', thuộc ' + p['parent'] if p.get('parent') else ''}): {p['text']}"
                          for p in plan_items)
        prompt = (
            "Tách báo cáo tiến độ dưới đây thành các nhận định (claim), rồi tách mỗi nhận định thành các nhận định "
            "nguyên tử: mỗi nhận định nguyên tử nêu một sự việc, tự đủ nghĩa, không thêm thông tin, phủ hết nhận định "
            "gốc. Khi nhận định nói về một công việc có tiêu chí nghiệm thu, ưu tiên tách theo các tiêu chí đó.\n"
            "Với mỗi nhận định nguyên tử: claim_type = 'result' nếu nêu kết quả định lượng, ngược lại 'progress'; "
            "reported_progress = mức tiến triển được khẳng định (COMPLETED / IN_PROGRESS / NOT_STARTED, null nếu "
            "không khẳng định); target_code = mã đối tượng trong kế hoạch mà nhận định nói tới (ưu tiên tiêu chí "
            "AC… nếu khớp), null nếu không rõ. Bỏ qua câu không phải nhận định về công việc.\n\n"
            f"KẾ HOẠCH:\n{items}\n\nBÁO CÁO:\n{report_text}"
        )
        return self._ask(prompt, DECOMPOSE_SCHEMA, 8000, task="decompose", check=_check_claims)["claims"]

    def describe_artifact(self, artifact_type: str, title: str, content: str, meta: dict) -> str:
        meta = {k: v for k, v in meta.items() if k not in _META_SKIP}
        prompt = (f"Viết mô tả ngắn (tối đa 120 từ) cho sản phẩm loại '{artifact_type}' tên '{title}' để phục vụ "
                  f"tìm kiếm: nó chứa gì, làm gì, các định danh quan trọng. Siêu dữ liệu: {json.dumps(meta, ensure_ascii=False)[:1500]}\n"
                  f"NỘI DUNG:\n{(content or '')[:12000]}")
        return self._ask(prompt, TEXT_SCHEMA, 1500, task="describe", check=_check_text)["text"]

    def classify_link(self, target: dict, candidate: dict) -> dict:
        is_claim = target["type"] == "atomic_claim"
        options = "supports | refutes | none" if is_claim else "satisfies | violates | relates_to | none"
        prompt = (
            f"Đích ({'nhận định trong báo cáo' if is_claim else 'tiêu chí nghiệm thu'}): {target['text']}\n"
            f"Ngữ cảnh: {target.get('context', '')}\n\n"
            f"Bằng chứng ứng viên (trích từ {candidate.get('artifact_type')} '{candidate.get('title')}', vị trí "
            f"{json.dumps(candidate.get('locator'), ensure_ascii=False)}):\n<<<\n{candidate['excerpt'][:6000]}\n>>>\n\n"
            f"Bằng chứng có liên quan tới đích không, và nếu có thì theo quan hệ nào ({options})? "
            "Nếu liên quan nhưng không đủ để nói ủng hộ hay bác bỏ thì chọn relates_to (với tiêu chí) hoặc none. "
            "rationale phải trích nguyên văn phần nội dung làm căn cứ. confidence trong [0, 1]."
        )
        return self._ask(prompt, CLASSIFY_SCHEMA, 2000, task="classify_link", check=_check_classify)

    def interpret_signal(self, package: dict) -> str:
        prompt = ("Diễn giải ngắn gọn (tối đa 80 từ) cho giảng viên về phát hiện dưới đây, CHỈ dựa trên các căn cứ "
                  "trong gói; nêu rõ điều hệ thống chưa kết luận. Không đưa ra quyết định. Viết tiếng Việt tự "
                  "nhiên, dùng đúng cách gọi trong gói, không chèn mã tiếng Anh.\n"
                  + json.dumps(_brief(package), ensure_ascii=False)[:10000])
        return "[Gợi ý do LLM diễn giải] " + self._ask(prompt, TEXT_SCHEMA, 1500, task="interpret", check=_check_text)["text"]

    def extract_plan(self, text: str, context: dict) -> dict:
        from .plan_extract import assemble

        start = context.get("start")
        members = ", ".join(mb["name"] for mb in context.get("members", []))
        prompt = (
            "Trích kế hoạch thực hiện từ đề cương đề tài dưới đây.\n"
            "- goals: các mục tiêu của đề tài, đúng như đề cương nêu.\n"
            "- milestones: các giai đoạn/mốc theo thứ tự thời gian; due là hạn dạng YYYY-MM-DD nếu đề cương nêu "
            "(ngày cụ thể, hoặc 'tuần n' tính từ ngày bắt đầu), null nếu không nêu; goal_indexes là chỉ số (từ 0) "
            "các mục tiêu mà giai đoạn hướng tới.\n"
            "- tasks: các công việc; milestone_index là chỉ số giai đoạn chứa công việc; assignee_name là tên người "
            "phụ trách nếu có; depends_on_indexes là chỉ số các công việc phải xong trước (chỉ khi đề cương nói rõ); "
            "criteria là tiêu chí nghiệm thu/kết quả mong đợi của công việc.\n"
            "Mỗi mục kèm source_quote là một đoạn trích nguyên văn ngắn (một dòng) từ đề cương. Không thêm mục mà "
            "đề cương không nêu; bỏ qua phần bối cảnh, phương pháp, tài liệu tham khảo.\n\n"
            f"Ngày bắt đầu đề tài: {start.date().isoformat() if start else 'không rõ'}. Thành viên: {members or 'không rõ'}.\n\n"
            f"ĐỀ CƯƠNG:\n{text[:60000]}"
        )

        def check(out: dict) -> dict | None:
            """Chế độ json_object không ràng buộc schema: JSON đúng cú pháp vẫn có thể sai bên trong, nên thử ghép luôn."""
            if _check_plan(out) is None:
                return None
            try:
                assemble(out, text, start, context.get("end"), context.get("members"))
            except (KeyError, TypeError, ValueError, IndexError, AttributeError):
                return None
            return out

        out = self._ask(prompt, PLAN_SCHEMA, 16000, task="extract_plan", check=check,
                        anchor=start.date() if isinstance(start, datetime) else None)
        return assemble(out, text, start, context.get("end"), context.get("members"))


# Mã trong gói căn cứ -> chữ người đọc hiểu (cùng cách gọi với frontend/src/lib/vocab.js), để lời diễn giải không lặp lại mã
_WORDS = {
    "NOT_STARTED": "chưa bắt đầu", "IN_PROGRESS": "đang thực hiện", "COMPLETED": "hoàn thành", "UNKNOWN": "chưa xác định",
    "SUPPORTED": "có căn cứ", "REFUTED": "bị bác bỏ", "INSUFFICIENT": "chưa đủ căn cứ", "CONFLICTING": "mâu thuẫn",
    "NO_EVIDENCE": "chưa có bằng chứng", "PARTIAL_SUPPORT": "mới có căn cứ một phần",
    "GOAL_NOT_ASSESSED": "chưa đánh giá mức đạt mục tiêu",
    "CONSISTENT": "khớp", "BEHIND": "chậm hơn", "AHEAD": "nhanh hơn", "UNDETERMINED": "chưa so được",
    "supports": "ủng hộ", "refutes": "bác bỏ", "satisfies": "đáp ứng", "violates": "không đáp ứng", "relates_to": "liên quan",
    "PROPOSED": "chờ xác nhận", "CONFIRMED": "đã xác nhận", "REJECTED": "đã bác bỏ",
}
_PAIRS = {"ES-RS": "báo cáo so với kế hoạch", "ES-OS": "bằng chứng so với kế hoạch", "RS-OS": "bằng chứng so với báo cáo"}
_CODES = re.compile(r"\b(" + "|".join(sorted(_WORDS, key=len, reverse=True)) + r")\b")


def _words(v) -> str | None:
    return _CODES.sub(lambda mt: _WORDS[mt.group(1)], v) if isinstance(v, str) else v


def _brief(p: dict) -> dict:
    """Phần của gói căn cứ mà LLM cần để diễn giải. Bỏ id, tài khoản và ngày giờ: LLM không cần, và bỏ đi thì cùng một
    tình huống cho cùng một yêu cầu (dùng lại được cache và bản ghi)."""
    sb, eb = p["state_basis"], p["evidence_basis"]

    def ev(rows: list[dict]) -> list[dict]:
        return [{"sản phẩm": e["artifact"]["title"], "quan hệ": f"{_words(e['link_type'])} {e.get('target')}",
                 "trạng thái liên kết": _words(e["status"]), "cần kiểm tra lại": bool(e.get("needs_recheck") or e.get("stale")),
                 "đoạn trích": e.get("excerpt"), "lý do liên kết": _words(e.get("rationale"))} for e in rows]

    return {
        "đối tượng": p["object"].get("label"), "phát hiện": p["risk"]["title"],
        "tiến triển": {"theo kế hoạch": _words(sb.get("ES")), "theo báo cáo của sinh viên": _words(sb.get("RS")),
                       "theo bằng chứng": _words(sb.get("OS"))},
        "kết quả kiểm chứng": _words(sb.get("verification")), "lý do kiểm chứng": _words(sb.get("reason")),
        "sai lệch": {_PAIRS[pair]: _words(d["result"]) for pair, d in sb.get("discrepancies", {}).items()},
        "tiêu chí chưa có bằng chứng": eb.get("missing", []),
        "nhận định trong báo cáo": [{"nội dung": c["text"], "mức được báo": _words(c.get("reported_progress")),
                                     "nói về": c.get("target"), "kiểm chứng": _words(c.get("verification")),
                                     "lý do": _words(c.get("rationale"))} for c in eb.get("claims", [])],
        "giới hạn": [_words(re.sub(r", dữ liệu tới [\d/: ]+\d", "", x)) for x in p.get("limits", [])],
        "hành động đề xuất": p.get("suggested_action"),
        # danh sách dài để cuối: lời nhắc bị cắt ở 10 000 ký tự
        "bằng chứng ủng hộ": ev(eb.get("supporting", [])), "bằng chứng bác bỏ": ev(eb.get("refuting", [])),
        "sản phẩm liên quan": ev(eb.get("related", [])),
        "bằng chứng chưa dùng được": ev(eb.get("pending_or_recheck", [])),
    }


_PROGRESS = {"NOT_STARTED", "IN_PROGRESS", "COMPLETED"}


# Kiểm tra cấu trúc đầu ra. Với đầu ra đúng schema các hàm không đổi gì.
def _check_text(out: dict) -> dict | None:
    t = out.get("text")
    return out if isinstance(t, str) and t.strip() else None


def _check_classify(out: dict) -> dict | None:
    if out.get("decision") not in DECISIONS:
        return None
    try:
        conf = max(0.0, min(1.0, float(out.get("confidence", 0.5))))
    except (TypeError, ValueError):
        conf = 0.5
    return {**out, "rationale": str(out.get("rationale") or ""), "confidence": conf}


def _check_plan(out: dict) -> dict | None:
    return out if all(isinstance(out.get(k), list) for k in ("goals", "milestones", "tasks")) else None


def _check_claims(out: dict) -> dict | None:
    claims = out.get("claims")
    if not isinstance(claims, list):
        return None
    cleaned = []
    for c in claims:
        if not isinstance(c, dict) or not isinstance(c.get("text"), str) or not isinstance(c.get("atomic"), list):
            return None
        atoms = []
        for a in c["atomic"]:
            if not isinstance(a, dict) or not isinstance(a.get("text"), str):
                return None
            rp, tc = a.get("reported_progress"), a.get("target_code")
            atoms.append({**a, "claim_type": a.get("claim_type") if a.get("claim_type") in ("progress", "result") else "progress",
                          "reported_progress": rp if rp in _PROGRESS else None,
                          "target_code": tc.strip() if isinstance(tc, str) and tc.strip() else None})
        cleaned.append({**c, "atomic": atoms})
    return {**out, "claims": cleaned}
