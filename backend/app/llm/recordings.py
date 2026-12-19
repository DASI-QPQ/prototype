"""Bản ghi đầu ra LLM thật cho dữ liệu mẫu (kịch bản, danh mục tình huống, kiểm thử).

Mỗi dòng của `recordings/<mô hình>.jsonl` là đầu ra đã kiểm tra cấu trúc của một lời gọi thật, nhận ra bằng khóa
sha256(mô hình + SYSTEM + lời nhắc + schema). Cùng đầu vào thì đọc lại bản ghi nên dữ liệu mẫu chạy được khi không có
khóa API và cho kết quả lặp lại được; đầu vào khác luôn gọi LLM. Ghi lại bằng `python -m scripts.record_llm`.

Kịch bản luôn kết thúc “hôm qua” nên ngày trong đề cương mẫu đổi theo ngày chạy. Lời nhắc có ngày (trích kế hoạch)
truyền `anchor`: khóa được tính với ngày quy về số ngày kể từ anchor, và ngày trong đầu ra được dời theo.
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import re
import threading
from datetime import date, timedelta
from pathlib import Path

log = logging.getLogger("egrs.llm")

DIR = Path(__file__).with_name("recordings")
_DATES = re.compile(r"\b(?:(\d{4})-(\d{2})-(\d{2})|(\d{2})/(\d{2})/(\d{4}))(?!\d)")
_lock = threading.Lock()


def _sub_dates(text: str, fn) -> str:
    def one(mt: re.Match) -> str:
        iso = mt.group(1) is not None
        y, mo, d = (mt.group(1), mt.group(2), mt.group(3)) if iso else (mt.group(6), mt.group(5), mt.group(4))
        try:
            return fn(date(int(y), int(mo), int(d)), iso)
        except (ValueError, OverflowError):
            return mt.group(0)

    return _DATES.sub(one, text)


def relative(text: str, anchor: date) -> str:
    """Ngày tuyệt đối -> số ngày kể từ anchor, để khóa không phụ thuộc ngày chạy."""
    return _sub_dates(text, lambda d, iso: f"<{'iso' if iso else 'vn'}:{(d - anchor).days:+d}>")


def shift(value, days: int):
    """Dời mọi ngày trong đầu ra (kể cả trong đoạn trích) đi `days` ngày, giữ nguyên cách viết."""
    if not days:
        return value
    if isinstance(value, str):
        return _sub_dates(value, lambda d, iso: (d + timedelta(days=days)).strftime("%Y-%m-%d" if iso else "%d/%m/%Y"))
    if isinstance(value, list):
        return [shift(v, days) for v in value]
    if isinstance(value, dict):
        return {k: shift(v, days) for k, v in value.items()}
    return value


def make_key(model: str, system: str, prompt: str, schema: dict, anchor: date | None = None) -> str:
    body = relative(prompt, anchor) if anchor else prompt
    return hashlib.sha256((model + "\n" + system + "\n" + body + "\n"
                           + json.dumps(schema, sort_keys=True, ensure_ascii=False)).encode("utf-8")).hexdigest()


def path_for(model: str) -> Path:
    return DIR / (re.sub(r"[^\w.-]+", "_", model) + ".jsonl")


def load_file(path: Path) -> dict[str, dict]:
    if not path.is_file():
        return {}
    out = {}
    for n, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
            out[rec["key"]] = rec
        except (ValueError, KeyError, TypeError):
            log.warning("Bản ghi LLM hỏng ở %s dòng %d, bỏ qua", path.name, n)
    return out


def replay(rec: dict, anchor: date | None) -> dict:
    """Đầu ra của bản ghi; có anchor thì dời ngày từ lần ghi sang lần chạy này."""
    if anchor and rec.get("anchor"):
        return shift(copy.deepcopy(rec["out"]), (anchor - date.fromisoformat(rec["anchor"])).days)
    return copy.deepcopy(rec["out"])  # nơi gọi ghi thêm trường vào đầu ra; bản ghi trong bộ nhớ phải giữ nguyên


def record(model: str, key: str, task: str, prompt: str, out: dict, anchor: date | None) -> dict:
    """`hint` là đuôi lời nhắc, để người đọc tệp bản ghi biết đầu ra thuộc yêu cầu nào."""
    rec = {"key": key, "model": model, "task": task, "hint": " ".join(prompt[-160:].split()), "out": out}
    if anchor:
        rec["anchor"] = anchor.isoformat()
    return rec


def append(path: Path, rec: dict) -> None:
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
