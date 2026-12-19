"""Cấu hình nguyên mẫu. Các ngưỡng là tham số của bộ quy tắc (D4 §5.2, GD3 mục Ghi chú)."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND = Path(__file__).resolve().parents[1]  # không phụ thuộc thư mục chạy lệnh


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND / ".env", extra="ignore")

    database_url: str = "postgresql+psycopg://egrs:egrs@db:5432/egrs"

    # LLM: dữ liệu mẫu đọc bản ghi có sẵn (app/llm/recordings) nên không cần khóa. Có khóa thì nội dung mới nhập vào
    # được gửi tới DeepSeek; khóa đặt trong backend/.env, không commit.
    deepseek_api_key: str | None = None
    deepseek_model: str = "deepseek-flash"
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_max_tokens: int = 8000     # trần token ra mỗi lời gọi
    llm_timeout: float = 120.0          # giây cho mỗi lời gọi
    llm_max_calls: int = 0              # trần số lời gọi thật mỗi tiến trình; 0 = không giới hạn
    llm_record: str | None = None       # tệp .jsonl nhận bản ghi đầu ra LLM (scripts/record_llm.py)

    # Tham số bộ quy tắc giám sát (MR12, MR13, MR14 – LLR-08.4, LLR-08.6)
    stale_days: int = 14            # [S] số ngày không có bằng chứng mới -> đình trệ
    due_soon_days: int = 7          # số ngày trước hạn mốc để nhắc
    period_days: int = 14           # độ dài một kỳ báo cáo
    activity_spike_commits: int = 5  # số commit trong kỳ coi là "hoạt động tăng"

    # Truy xuất (C4)
    retrieval_top_k: int = 5
    rrf_k: int = 60

    seed_on_start: bool = True


settings = Settings()
