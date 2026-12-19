"""LLM qua DeepSeek API (khóa đặt trong DEEPSEEK_API_KEY).

API theo định dạng OpenAI: POST {DEEPSEEK_BASE_URL}/chat/completions. Gọi bằng httpx, không dùng SDK.
- Tắt chế độ suy nghĩ (`thinking: {type: disabled}`) để giảm token ra và thời gian.
- Chế độ JSON chỉ có `json_object` (không ràng buộc schema): prompt kèm schema rút gọn và một ví dụ JSON, và phải
  chứa chữ "json". Cấu trúc bên trong được kiểm tra lại ở PromptedLLM.
- Ném LLMError khi: thiếu khóa, content rỗng/toàn khoảng trắng (API thay phần không phải JSON bằng dấu cách),
  finish_reason == "length" (bị cắt), JSON hỏng hoặc thiếu khóa bắt buộc cấp trên, HTTP 401/402/422/429/5xx, timeout.
- Đếm token: prompt_cache_hit_tokens, prompt_cache_miss_tokens, completion_tokens (giá khác nhau giữa hit và miss).
Khóa API chỉ nằm trong tiêu đề Authorization của từng yêu cầu; không ghi log.
"""
from __future__ import annotations

import json
import time

import httpx

from ..config import settings
from .base import LLMError
from .prompted import SYSTEM, PromptedLLM

JSON_RULE = ("Chỉ trả về đúng một đối tượng json hợp lệ theo định dạng được yêu cầu, không kèm giải thích, "
             "không bọc trong ```.")

# Ví dụ minh họa định dạng (không phải dữ liệu thật) cho từng tác vụ
EXAMPLES = {
    "decompose": {"claims": [{"text": "Đã cài đặt hàm X và kiểm thử đơn vị đã chạy qua.", "atomic": [
        {"text": "Đã cài đặt hàm X", "claim_type": "progress", "reported_progress": "COMPLETED", "target_code": "AC1"},
        {"text": "Kiểm thử đơn vị đã chạy qua", "claim_type": "progress", "reported_progress": "COMPLETED", "target_code": "AC2"}]}]},
    "describe": {"text": "Mã nguồn Python huấn luyện mô hình ...; định danh chính: train(), evaluate()."},
    "interpret": {"text": "Báo cáo khẳng định T3 đã xong nhưng chưa có bằng chứng ...; hệ thống chưa kết luận ..."},
    "classify_link": {"decision": "relates_to", "rationale": "Trích: \"...\"", "confidence": 0.6},
    "extract_plan": {
        "goals": [{"description": "Mục tiêu 1", "source_quote": "1. Mục tiêu 1"}],
        "milestones": [{"name": "Giai đoạn 1", "due": "2026-01-31", "goal_indexes": [0], "source_quote": "Giai đoạn 1 ..."}],
        "tasks": [{"title": "Công việc A", "milestone_index": 0, "assignee_name": "Nguyễn Văn B", "due": None,
                   "depends_on_indexes": [], "criteria": [{"description": "Tiêu chí của A", "source_quote": "..."}],
                   "source_quote": "- Công việc A ..."}]},
}


def sketch(s: dict):
    """Schema JSON -> khung rút gọn: {"khóa": "kiểu"}, [phần tử], enum viết a|b|null."""
    if "enum" in s:
        return "|".join("null" if v is None else str(v) for v in s["enum"])
    t = s.get("type")
    if isinstance(t, list):
        return "|".join(t)
    if t == "object":
        return {k: sketch(v) for k, v in s.get("properties", {}).items()}
    if t == "array":
        return [sketch(s.get("items", {}))]
    return t


def format_block(schema: dict, task: str) -> str:
    lines = ["ĐỊNH DẠNG json TRẢ VỀ (mọi khóa đều bắt buộc; null khi không có giá trị):",
             json.dumps(sketch(schema), ensure_ascii=False)]
    if task in EXAMPLES:
        lines += ["Ví dụ minh họa định dạng (không phải dữ liệu thật):", json.dumps(EXAMPLES[task], ensure_ascii=False)]
    return "\n".join(lines)


class DeepSeekLLM(PromptedLLM):
    def __init__(self, client: httpx.Client | None = None):
        super().__init__()
        self.model = settings.deepseek_model
        self.name = f"deepseek:{self.model}"
        self.client = client or httpx.Client(timeout=settings.llm_timeout)

    def has_credentials(self) -> bool:
        return bool(settings.deepseek_api_key)

    def messages(self, prompt: str, schema: dict, task: str) -> list[dict]:
        # phần cố định (system + định dạng) đặt trước để DeepSeek tự cache tiền tố giữa các lời gọi cùng tác vụ
        return [{"role": "system", "content": SYSTEM + " " + JSON_RULE},
                {"role": "user", "content": format_block(schema, task) + "\n\n" + prompt}]

    def request_chars(self, prompt: str, schema: dict, task: str) -> int:
        return sum(len(m["content"]) for m in self.messages(prompt, schema, task))

    def _fail(self, counter: str, kind: str, msg: str, retry: bool | None = None) -> LLMError:
        self.usage[counter] += 1
        return LLMError(msg, kind, retry)

    def _call(self, prompt: str, schema: dict, max_tokens: int = 4000, task: str = "other") -> dict:
        self._tally(task)
        msgs = self.messages(prompt, schema, task)
        self.usage["prompt_chars"] += sum(len(m["content"]) for m in msgs)
        body = {"model": self.model, "messages": msgs, "thinking": {"type": "disabled"},
                "response_format": {"type": "json_object"}, "temperature": 0.0, "stream": False,
                "max_tokens": min(max_tokens, settings.deepseek_max_tokens)}
        # khi quá tải, API giữ kết nối bằng các dòng trống nên thời gian chờ của httpx (tính theo từng lần đọc) không đủ:
        # đọc dần và dừng khi cả lời gọi vượt LLM_TIMEOUT
        deadline = time.monotonic() + settings.llm_timeout
        raw = b""
        try:
            with self.client.stream("POST", settings.deepseek_base_url.rstrip("/") + "/chat/completions", json=body,
                                    headers={"Authorization": f"Bearer {settings.deepseek_api_key}"}) as resp:
                for chunk in resp.iter_bytes():
                    raw += chunk
                    if time.monotonic() > deadline:
                        raise httpx.ReadTimeout("quá LLM_TIMEOUT")
        except httpx.TimeoutException as e:  # không thử lại: người dùng (hoặc khóa của đề tài) đã chờ hết LLM_TIMEOUT
            raise self._fail("api_errors", "api", "DeepSeek API quá thời gian chờ", retry=False) from e
        except httpx.HTTPError as e:
            raise self._fail("api_errors", "api", f"không kết nối được DeepSeek API ({type(e).__name__})") from e
        if resp.status_code != 200:
            # 401/403 sai khóa, 402 hết số dư; 400/413/422 riêng yêu cầu này không hợp lệ; 429 vượt tần suất, 5xx quá tải
            if resp.status_code in (401, 402, 403):
                raise self._fail("api_errors", "config", f"DeepSeek API lỗi {resp.status_code}")
            text = raw.decode("utf-8", "replace").lower()
            if resp.status_code == 400 and "model" in text and "exist" in text:
                # sai DEEPSEEK_MODEL: mọi yêu cầu đều hỏng, không phải riêng yêu cầu này
                raise self._fail("api_errors", "config", f"DeepSeek API không có mô hình {self.model}")
            bad_request = resp.status_code in (400, 413, 422)
            raise self._fail("api_errors", "output" if bad_request else "api", f"DeepSeek API lỗi {resp.status_code}",
                             retry=not bad_request)
        try:
            data = json.loads(raw)
        except ValueError as e:
            raise self._fail("api_errors", "api", "DeepSeek API trả về không phải JSON") from e
        self._count_tokens(data.get("usage") or {})
        choice = (data.get("choices") or [{}])[0]
        content = ((choice.get("message") or {}).get("content") or "")
        if choice.get("finish_reason") == "length":
            raise self._fail("truncated", "output", "đầu ra DeepSeek bị cắt (finish_reason=length)", retry=False)
        if not content.strip():
            raise self._fail("json_errors", "output", "DeepSeek trả về nội dung rỗng")
        try:
            out = json.loads(content)
        except json.JSONDecodeError as e:
            raise self._fail("json_errors", "output", "JSON không hợp lệ") from e
        if not isinstance(out, dict):
            raise self._fail("json_errors", "output", "JSON không phải đối tượng")
        if missing := [k for k in schema.get("required", []) if k not in out]:
            raise self._fail("json_errors", "output", "JSON thiếu khóa bắt buộc " + ", ".join(missing))
        return out

    def _count_tokens(self, usage: dict) -> None:
        u = self.usage
        hit = int(usage.get("prompt_cache_hit_tokens") or 0)
        miss = int(usage.get("prompt_cache_miss_tokens") or 0)
        if not hit and not miss:
            miss = int(usage.get("prompt_tokens") or 0)
        out = int(usage.get("completion_tokens") or 0)
        u["prompt_cache_hit_tokens"] += hit
        u["prompt_cache_miss_tokens"] += miss
        u["completion_tokens"] += out
        u["input_tokens"] += hit + miss
        u["output_tokens"] += out
