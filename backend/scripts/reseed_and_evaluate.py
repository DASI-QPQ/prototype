"""Xóa dữ liệu, phát lại kịch bản và in kết quả đánh giá (dùng khi phát triển / trong container).

    python -m scripts.reseed_and_evaluate [--no-reset] [--verbose] [--cases]

--cases: chạy thêm danh mục tình huống (app/evaluation/cases_expected.json), in kết quả hai lớp và
         ghi docs/minh-chung/data/ (danh-muc-tinh-huong.{json,md}, danh-gia-kich-ban.json).
"""
import sys
import time

from app.db import SessionLocal, init_db, reset_db
from app.evaluation.runner import run_evaluation
from app.seed.scenario import seed

if __name__ == "__main__":
    verbose = "--verbose" in sys.argv
    if "--no-reset" not in sys.argv:
        reset_db()
        db = SessionLocal()
        t = time.time()
        pid = seed(db)
        db.commit()
        print(f"seeded project {pid} in {time.time() - t:.1f}s")
    db = SessionLocal()
    r = run_evaluation(db, 1)
    print(f"PASSED {r['passed']}/{r['total']}  metrics={r['metrics']}")
    for s in r["sections"]:
        print(f"== {s['id']} {s['name']}: {s['passed']}/{s['total']} {s.get('metrics', '')}")
        for c in s["checks"]:
            if not c["pass"] or verbose:
                print(("   ok  " if c["pass"] else "   FAIL ") + f"{c['id']} {c['desc']} | exp {c['expected']} | got {c['actual']}")
        for e in s.get("extra", []):
            if e["unexpected"]:
                print(f"   (ngoài kỳ vọng @ {e['at']}) {', '.join(e['unexpected'])}")
        if verbose:
            for p in s.get("proposals", []):
                print("   proposal", p)
    if "--cases" in sys.argv:
        from app.evaluation.cases import print_cases, run_cases, write_outputs

        with SessionLocal() as db:
            t = time.time()
            cr = run_cases(db, scenario_pid=1)
            db.commit()
        print(f"\n== Danh mục tình huống ({time.time() - t:.1f}s)")
        print_cases(cr, verbose)
        print("ghi", *write_outputs(cr, scenario=r))
