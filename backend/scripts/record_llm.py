"""Ghi đầu ra LLM thật cho dữ liệu mẫu vào app/llm/recordings/<mô hình>.jsonl.

    python -m scripts.record_llm --dry-run        # không gọi API: đếm lời gọi còn thiếu bản ghi, ước tính chi phí
    python -m scripts.record_llm --max-calls 800  # phát lại kịch bản, danh mục tình huống và bộ kiểm thử, ghi bản ghi

Cần chạy lại khi đổi lời nhắc, schema, mô hình hoặc dữ liệu của kịch bản: khóa bản ghi tính từ toàn bộ yêu cầu nên yêu
cầu mới không có bản ghi, kiểm thử và CI (không có khóa API) sẽ báo thiếu. Yêu cầu đã có trong bản ghi không gọi lại
API. Đầu ra được ghi nguyên như mô hình trả về; không sửa tay để khớp kỳ vọng của bộ đánh giá.

Chạy trên CSDL riêng `<db>_record` (tạo rồi xóa), không đụng tới CSDL đang dùng.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
BASE_URL = os.environ.get("DATABASE_URL", "postgresql+psycopg://egrs:egrs@localhost:55433/egrs_nv5")
DB_URL = re.sub(r"/([^/?]+)(\?.*)?$", r"/\1_record\2", BASE_URL)
os.environ["DATABASE_URL"] = DB_URL

from app.config import settings  # noqa: E402
from app.llm import base, recordings  # noqa: E402

# USD / triệu token (12/2026, giá giờ cao điểm, để ước tính thận trọng): vào trượt cache, vào trúng cache, ra
PRICE = {"miss": 0.30, "hit": 0.006, "out": 1.20}
OUT_EST = {"describe": 350, "classify_link": 300, "interpret": 350, "decompose": 1800, "extract_plan": 3500}  # token ra
CHARS_PER_TOKEN = 3.0  # tiếng Việt có dấu + JSON; ước tính thô, thường lệch ±30%


def cost(u: dict) -> float:
    return (u["prompt_cache_miss_tokens"] * PRICE["miss"] + u["prompt_cache_hit_tokens"] * PRICE["hit"]
            + u["completion_tokens"] * PRICE["out"]) / 1e6


def admin_sql(sql: str) -> None:
    import psycopg

    plain = DB_URL.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(plain.rsplit("/", 1)[0] + "/postgres", autocommit=True) as conn:
        conn.execute(sql)


def replay() -> dict:
    """Phát lại kịch bản, chạy bộ đánh giá và danh mục tình huống trên CSDL riêng."""
    from app.db import SessionLocal, engine, reset_db
    from app.evaluation.cases import run_cases
    from app.evaluation.runner import run_evaluation
    from app.seed.scenario import seed

    name = DB_URL.rsplit("/", 1)[1].split("?")[0]
    admin_sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    admin_sql(f'CREATE DATABASE "{name}"')
    try:
        reset_db()
        with SessionLocal() as db:
            pid = seed(db)
            db.commit()
        with SessionLocal() as db:
            report = run_evaluation(db, pid)
        with SessionLocal() as db:
            run_cases(db, scenario_pid=pid)
            db.rollback()
        return report
    finally:
        engine.dispose()
        admin_sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def dry_run(dump: Path | None) -> None:
    """Thay lời gọi bằng đầu ra tối thiểu; số lời gọi thật có thể lệch vì các bước sau phụ thuộc đầu ra bước trước."""
    llm = base.get_llm()
    need: dict[str, list[int]] = {}
    prompts: list[str] = []
    stub = {"decompose": {"claims": []}, "describe": {"text": "mô tả"}, "interpret": {"text": "diễn giải"},
            "classify_link": {"decision": "none", "rationale": "", "confidence": 0.5},
            "extract_plan": {"goals": [], "milestones": [], "tasks": []}}

    def fake(key, prompt, schema, max_tokens, task, check):
        need.setdefault(task, []).append(llm.request_chars(prompt, schema, task))
        prompts.append(f"[{task}]\n{prompt}")
        return stub[task]

    settings.llm_record = None
    llm._live = fake
    replay()
    tin = sum(int(n / CHARS_PER_TOKEN) for v in need.values() for n in v)
    tout = sum(OUT_EST[t] * len(v) for t, v in need.items())
    print(f"{llm.name}: {sum(map(len, need.values()))} yêu cầu chưa có bản ghi, chưa kể yêu cầu riêng của pytest "
          + str({t: len(v) for t, v in sorted(need.items())}))
    print(f"~{tin:,} token vào, ~{tout:,} token ra, ước tính ~{(tin * PRICE['miss'] + tout * PRICE['out']) / 1e6:.2f} USD")
    if dump:  # để đọc lại đúng nội dung sẽ gửi trước khi gọi API
        dump.write_text("\n\n========\n".join(prompts), encoding="utf-8")
        print("nội dung sẽ gửi:", dump)


def merge(sources: list[Path], target: Path, keep_old: bool) -> int:
    """Gộp bản ghi của đúng mô hình theo khóa; không giữ bản cũ thì các bản ghi không còn được hỏi tới bị bỏ."""
    model = base.get_llm().model
    recs = recordings.load_file(target) if keep_old else {}
    for src in sources:
        for key, rec in recordings.load_file(src).items():
            if rec.get("model", model) == model:
                recs.setdefault(key, rec)
    target.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted(recs.values(), key=lambda r: (r["task"], r["key"]))
    target.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8", newline="\n")
    return len(rows)


def main() -> None:
    ap = argparse.ArgumentParser(description="Ghi đầu ra LLM thật cho dữ liệu mẫu")
    ap.add_argument("--dry-run", action="store_true", help="không gọi API; đếm yêu cầu và ước tính chi phí")
    ap.add_argument("--max-calls", type=int, default=800, help="trần lời gọi thật cho mỗi tiến trình (mặc định 800)")
    ap.add_argument("--no-tests", action="store_true", help="không chạy pytest (bỏ các yêu cầu riêng của kiểm thử)")
    ap.add_argument("--dump", type=Path, help="cùng --dry-run: ghi các lời nhắc sẽ gửi ra tệp này")
    args = ap.parse_args()
    llm = base.get_llm()
    target = recordings.path_for(llm.model)

    if args.dry_run:
        dry_run(args.dump)
        return
    if not llm.has_credentials():
        sys.exit("Chưa có khóa API; đặt DEEPSEEK_API_KEY trong backend/.env.")

    tmp = Path(tempfile.mkdtemp(prefix="egrs-record-")) / "llm.jsonl"
    settings.llm_record, settings.llm_max_calls = str(tmp), args.max_calls
    t0 = time.perf_counter()
    report = replay()
    u = llm.usage
    print(f"Kịch bản: {report['passed']}/{report['total']} phép kiểm đạt, {time.perf_counter() - t0:.0f} s")
    for s in report["sections"]:
        for c in s["checks"]:
            if not c["pass"]:
                print(f"  KHÔNG ĐẠT {c['id']} {c['desc']} | kỳ vọng {c['expected']} | được {c['actual']}")
    print(f"Lời gọi: {u['calls']} {u['by_task']}; trùng {u['memo_hits']}, bản ghi {u['recording_hits']}, "
          f"lỗi {u['failed']} {u['failed_by_task']}; token vào {u['input_tokens']:,}, ra {u['output_tokens']:,}; ~{cost(u):.3f} USD")
    code, tests = 0, not args.no_tests
    if tests:
        merge([tmp], target, keep_old=True)  # pytest chạy ở tiến trình khác: cho nó đọc lại những gì vừa ghi
        env = {**os.environ, "DATABASE_URL": BASE_URL, "LLM_RECORD": str(tmp), "LLM_MAX_CALLS": str(args.max_calls)}
        code = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=BACKEND, env=env).returncode
    if u["failed"]:
        sys.exit(f"Có yêu cầu lỗi, bản ghi chưa được thay. Bản ghi tạm: {tmp}")
    # chạy đủ và kiểm thử đạt thì thay hẳn để bỏ bản ghi cũ; nếu không, giữ lại vì có thể thiếu yêu cầu riêng của kiểm thử
    complete = tests and code == 0
    print(f"{target}: {merge([tmp], target, keep_old=not complete)} bản ghi" + ("" if complete else " (đã giữ cả bản ghi cũ)"))
    if code:
        sys.exit("pytest có ca không đạt, xem ở trên.")


if __name__ == "__main__":
    main()
