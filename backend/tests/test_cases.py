"""Danh mục tình huống (góp ý GVHD, ý 5): lớp 1 – đầu ra khớp kỳ vọng đã commit trước khi chạy.

Chạy sau mọi kiểm thử khác (conftest.pytest_collection_modifyitems), trên các đề tài nhỏ riêng nên không ảnh hưởng đề tài kịch bản.
CHECK_INCREMENTAL vẫn bật: mọi cập nhật tăng dần trong các tình huống phải bằng tính lại toàn bộ.
"""


def test_case_catalog_layer1_passes(seeded):
    from app.db import SessionLocal
    from app.evaluation.cases import run_cases

    with SessionLocal() as db:
        r = run_cases(db)
        db.commit()
    fails = [(x["id"], x["expected"], x["actual"]) for c in r["layer1"]["cases"] for x in c["checks"] if not x["pass"]]
    assert not fails, fails
    assert len(r["layer1"]["cases"]) == 9
    # lớp 2 trên chính các tình huống: EGRS không đưa ra kết luận sai nào (chỉ đúng hoặc không kết luận)
    assert r["layer2"]["summary"]["egrs"]["sai"] == 0
