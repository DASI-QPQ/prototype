"""Hạ tầng kiểm thử tích hợp.

Kiểm thử API chạy trên một cơ sở dữ liệu riêng (mặc định: cùng máy chủ với DATABASE_URL, tên
`<db>_test`; đặt TEST_DATABASE_URL để đổi). Kịch bản mẫu được phát lại một lần cho cả phiên, và
bộ đánh giá E1–E11 chạy ngay sau đó, trước mọi kiểm thử có ghi dữ liệu.
Nếu không kết nối được PostgreSQL, các kiểm thử cần CSDL được bỏ qua; kiểm thử đơn vị vẫn chạy.
"""
import os
import re

import pytest

_base = os.environ.get("DATABASE_URL", "postgresql+psycopg://egrs:egrs@localhost:55433/egrs_nv5")
TEST_URL = os.environ.get("TEST_DATABASE_URL") or re.sub(r"/([^/?]+)(\?.*)?$", r"/\1_test\2", _base)
os.environ["DATABASE_URL"] = TEST_URL
os.environ["SEED_ON_START"] = "false"
if not os.environ.get("LLM_RECORD"):
    # kiểm thử chỉ đọc bản ghi (app/llm/recordings), không bao giờ gọi API dù backend/.env có khóa. Yêu cầu không có
    # bản ghi sẽ lỗi "chưa có khóa API": chạy `python -m scripts.record_llm` để ghi bổ sung.
    os.environ.update({"DEEPSEEK_API_KEY": "", "DEEPSEEK_MODEL": "deepseek-flash", "LLM_MAX_CALLS": "0"})


def _ensure_database() -> str | None:
    import psycopg

    plain = TEST_URL.replace("postgresql+psycopg://", "postgresql://")
    dbname = plain.rsplit("/", 1)[1].split("?")[0]
    admin = plain.rsplit("/", 1)[0] + "/postgres"
    try:
        with psycopg.connect(admin, autocommit=True, connect_timeout=3) as conn:
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", (dbname,)).fetchone():
                conn.execute(f'CREATE DATABASE "{dbname}"')
    except Exception as e:  # noqa: BLE001
        return f"không kết nối được PostgreSQL kiểm thử ({e.__class__.__name__})"
    return None


@pytest.fixture(scope="session")
def seeded():
    """Phát lại kịch bản trên CSDL kiểm thử và chạy bộ đánh giá; trả về kết quả đánh giá."""
    err = _ensure_database()
    if err:
        pytest.skip(err)
    from app.components import state_builder
    from app.db import SessionLocal, reset_db
    from app.evaluation.runner import run_evaluation
    from app.seed.scenario import seed

    # bất biến §4.3: mỗi lần cập nhật tăng dần (khi phát lại kịch bản và trong mọi kiểm thử API)
    # phải cho cùng kết quả với tính lại toàn bộ; nếu khác, recompute_affected ném AssertionError
    state_builder.CHECK_INCREMENTAL = True
    reset_db()
    with SessionLocal() as db:
        pid = seed(db)
        db.commit()
    with SessionLocal() as db:
        report = run_evaluation(db, pid)
    return {"pid": pid, "evaluation": report}


@pytest.fixture(scope="session")
def client(seeded):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


GV, SV_A, SV_B, SV_C = 1, 2, 3, 4  # thứ tự trong scenario.ACCOUNTS


def as_user(uid: int) -> dict:
    return {"X-User-Id": str(uid)}


def pytest_collection_modifyitems(items):
    """Danh mục tình huống tạo thêm đề tài : chạy sau mọi kiểm thử khác."""
    items.sort(key=lambda it: it.nodeid.startswith("tests/test_cases.py"))
