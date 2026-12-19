"""Giao diện LLM dùng ở năm chỗ của kiến trúc (D4 §2.2):
  C2 phân rã nhận định và trích kế hoạch, C3 sinh mô tả Artifact, C5 đề xuất liên kết, C10 diễn giải.
LLM không xác định trạng thái hay phát hiện (P6); mọi lần gọi được ghi vào C12.

Không có bộ xử lý thay thế: lời gọi không dùng được thì ném LLMError, nơi gọi tự quyết định (báo người dùng, hoặc
để trống). Trạng thái và phát hiện không cần LLM nên vẫn được tính.
"""
from __future__ import annotations

from typing import Protocol

PROMPT_VERSIONS = {
    "decompose": "p-decompose-v1",
    "describe": "p-describe-v2",  # v2: không gửi email tác giả
    "classify": "p-classify-v1",
    "interpret": "p-interpret-v2",  # v2: bỏ id, tài khoản, ngày giờ; trạng thái viết bằng chữ
    "extract_plan": "p-extract-plan-v1",
}


class LLMError(RuntimeError):
    """Lời gọi LLM không cho kết quả dùng được.

    kind: config (thiếu/sai khóa, hết số dư), cap (chạm LLM_MAX_CALLS), api (mạng, quá tải) – mọi lời gọi tiếp theo
    cũng sẽ lỗi, nơi gọi nên dừng; output (JSON hỏng, sai cấu trúc, bị cắt), refusal – chỉ riêng yêu cầu này.
    """

    def __init__(self, message: str, kind: str = "api", retry: bool | None = None):
        super().__init__(message)
        self.kind = kind
        self.retry = kind in ("api", "output") if retry is None else retry

    @property
    def unavailable(self) -> bool:
        return self.kind in ("config", "cap", "api")

    @property
    def user_message(self) -> str:
        return {
            "config": "Dịch vụ LLM chưa dùng được: thiếu khóa, khóa sai hoặc hết số dư.",
            "cap": "Máy chủ đã chạm trần số lời gọi LLM.",
            "api": "Dịch vụ LLM tạm thời không phản hồi.",
        }.get(self.kind, "LLM không trả về kết quả dùng được cho nội dung này.")


class LLMProvider(Protocol):
    name: str
    model: str

    def decompose_report(self, report_text: str, plan_items: list[dict]) -> list[dict]:
        """-> [{"text": claim, "atomic": [{"text", "claim_type", "reported_progress", "target_code"}]}]"""

    def describe_artifact(self, artifact_type: str, title: str, content: str, meta: dict) -> str: ...

    def classify_link(self, target: dict, candidate: dict) -> dict:
        """-> {"decision": satisfies|violates|supports|refutes|relates_to|none, "rationale", "confidence"}"""

    def interpret_signal(self, package: dict) -> str: ...

    def extract_plan(self, text: str, context: dict) -> dict:
        """C2, LLR-02.1–02.3. context = {start, end, members:[{name,email,login}]}
        -> {"spec": spec kế hoạch, "spans": {mã: {start, end, text}}, "warnings": [...]}"""

    def has_credentials(self) -> bool: ...

    def status(self) -> dict:
        """-> {"ready": bool, "error": thông báo lỗi gần nhất | None}"""


_provider: LLMProvider | None = None


def get_llm() -> LLMProvider:
    global _provider
    if _provider is None:
        from .deepseek_llm import DeepSeekLLM

        _provider = DeepSeekLLM()
    return _provider
