"""EGRS – nguyên mẫu ĐACN (NV5): hỗ trợ hướng dẫn và giám sát đề tài dựa trên bằng chứng."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from . import models as m
from .api import artifacts, evaluation, links, projects, reports, signals, states, trace
from .api.common import current_user, project_guard
from .components import pipeline
from .config import settings
from .db import SessionLocal, get_db, init_db, reset_db
from .llm.base import LLMError, get_llm

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("egrs")
STATUS = {"seeding": False, "seeded_project": None}


def _seed():
    from .seed.scenario import seed

    STATUS["seeding"] = True
    db = SessionLocal()
    try:
        STATUS["seeded_project"] = seed(db)
        db.commit()
    except Exception:
        db.rollback()
        log.exception("Nạp kịch bản lỗi")
    finally:
        db.close()
        STATUS["seeding"] = False


def tick_all():
    """Đến kỳ / đến mốc: tính lại ES và chạy bộ quy tắc giám sát (D4 Bảng 2.3, dòng cuối)."""
    db = SessionLocal()
    try:
        for pid in db.scalars(select(m.Project.id)):
            with pipeline.project_lock(pid):
                if pipeline.needs_tick(db, pid):
                    pipeline.tick(db, pid)
                    db.commit()
    except Exception:
        db.rollback()
        log.exception("tick lỗi")
    finally:
        db.close()


async def _ticker():
    while True:
        await asyncio.sleep(600)
        if not STATUS["seeding"]:
            await asyncio.to_thread(tick_all)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not get_llm().has_credentials():
        log.info("Chưa có DEEPSEEK_API_KEY: dữ liệu mẫu đọc từ bản ghi, nội dung mới không được LLM xử lý.")
    init_db()
    if settings.seed_on_start:
        await asyncio.to_thread(_seed)
    task = asyncio.create_task(_ticker())
    yield
    task.cancel()


app = FastAPI(title="EGRS – nguyên mẫu NV5", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
for r in (projects, reports, artifacts, links, states, signals, trace, evaluation):
    app.include_router(r.router, dependencies=[Depends(project_guard)])


@app.exception_handler(LLMError)
def llm_error(request: Request, e: LLMError):
    """Thao tác cần LLM ngay (tách báo cáo, trích đề cương): báo để người dùng thử lại hoặc tự nhập."""
    return JSONResponse({"detail": e.user_message}, status_code=503)


@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("select 1"))
    return {"ok": True, **STATUS}


@app.get("/api/system")
def system():
    llm = get_llm()
    return {"llm": llm.name, "model": llm.model, "llm_status": llm.status(),
            "params": {"stale_days": settings.stale_days, "due_soon_days": settings.due_soon_days,
                       "period_days": settings.period_days, "activity_spike_commits": settings.activity_spike_commits,
                       "retrieval_top_k": settings.retrieval_top_k, "rrf_k": settings.rrf_k}}


@app.post("/api/admin/reset")
def reset(db: Session = Depends(get_db), user: m.User = Depends(current_user)):
    """Xóa toàn bộ dữ liệu và phát lại kịch bản (dùng cho demo và đánh giá)."""
    if user.role != "supervisor":
        raise HTTPException(403)
    if STATUS["seeding"]:
        raise HTTPException(409, "Đang nạp kịch bản")
    # Phiên của request (dùng để đọc người dùng) đang giữ khóa đọc trên bảng users;
    # phải trả kết nối trước khi DROP TABLE, nếu không lệnh xóa bảng chờ chính request này.
    db.rollback()
    db.close()
    reset_db()
    _seed()
    return {"project_id": STATUS["seeded_project"]}
