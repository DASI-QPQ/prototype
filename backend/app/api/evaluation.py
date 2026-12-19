"""API đánh giá ban đầu trên kịch bản đại diện."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..evaluation.runner import run_evaluation
from .common import get_project

router = APIRouter(prefix="/api")


@router.get("/projects/{pid}/evaluation")
def evaluation(pid: int, db: Session = Depends(get_db)):
    get_project(db, pid)
    return run_evaluation(db, pid)
