"""Ghép bản trích có cấu trúc của LLM thành bản nháp kế hoạch. Phần LLM trích đúng hay không do E10 đo."""
from datetime import datetime, timezone

from app.components.plan_report_processor.plan import validate_plan
from app.llm.plan_extract import assemble

START = datetime(2026, 9, 7, tzinfo=timezone.utc)
END = datetime(2026, 12, 28, tzinfo=timezone.utc)
MEMBERS = [{"name": "Phạm Gia Bảo", "email": "bao@x.local", "login": "giabao"},
           {"name": "Võ Ngọc Lan", "email": "lan@x.local", "login": "lanvo"}]

# Đề mục viết hoa đánh số La Mã, mục tiêu đánh a), toàn bộ kế hoạch trong một bảng, hạn tính theo tuần.
TABLE_STYLE = """ĐỀ CƯƠNG NGHIÊN CỨU
I. GIỚI THIỆU
Hệ thống gợi ý tài liệu học tập cho sinh viên năm nhất.
II. MỤC TIÊU
a) Xây dựng bộ dữ liệu tương tác của 500 sinh viên
b) Mô hình gợi ý đạt Recall@10 ≥ 0.3
III. KẾ HOẠCH THỰC HIỆN
| Giai đoạn | Công việc | Thời gian | Người thực hiện | Kết quả |
|---|---|---|---|---|
| Thu thập dữ liệu | Khảo sát và thu log tương tác | Tuần 1–4 | Võ Ngọc Lan | Bộ dữ liệu 500 sinh viên |
| Thu thập dữ liệu | Làm sạch dữ liệu tương tác | Tuần 3–5 | Phạm Gia Bảo | Tệp `data/clean.csv` |
| Mô hình | Huấn luyện mô hình gợi ý | Tuần 6–10 | Phạm Gia Bảo | Recall@10 ≥ 0.3 trên tập kiểm thử |
| Mô hình | Viết báo cáo đánh giá | Tuần 11–12 | Võ Ngọc Lan | Báo cáo so sánh 2 mô hình |
IV. TÀI LIỆU THAM KHẢO
1. Ricci F., Recommender Systems Handbook.
"""


def _task(title, ms, quote, who=None, due=None, deps=(), crits=()):
    return {"title": title, "milestone_index": ms, "assignee_name": who, "due": due, "depends_on_indexes": list(deps),
            "criteria": [{"description": c, "source_quote": c} for c in crits], "source_quote": quote}


def test_structured_output_becomes_plan_spec():
    rows = TABLE_STYLE.splitlines()
    raw = {"goals": [{"description": "Xây dựng bộ dữ liệu tương tác của 500 sinh viên", "source_quote": rows[4]},
                     {"description": "Mô hình gợi ý đạt Recall@10 ≥ 0.3", "source_quote": rows[5]}],
           "milestones": [{"name": "Thu thập dữ liệu", "due": None, "goal_indexes": [0], "source_quote": rows[9]},
                          {"name": "Mô hình", "due": "tuần 12", "goal_indexes": [1], "source_quote": rows[11]}],
           "tasks": [_task("Khảo sát và thu log tương tác", 0, rows[9], "Võ Ngọc Lan", "Tuần 1–4", crits=["Bộ dữ liệu 500 sinh viên"]),
                     _task("Làm sạch dữ liệu tương tác", 0, rows[10], "Phạm Gia Bảo", "Tuần 3–5", [0], ["Tệp `data/clean.csv`"]),
                     _task("Huấn luyện mô hình gợi ý", 1, rows[11], "Bảo", "Tuần 6–10", [1], ["Recall@10 ≥ 0.3 trên tập kiểm thử"]),
                     _task("Viết báo cáo đánh giá", 1, rows[12], "Người ngoài", "2027-06-01", [9], ["Báo cáo so sánh 2 mô hình"])]}
    r = assemble(raw, TABLE_STYLE, START, END, MEMBERS)
    spec = r["spec"]
    assert [t["milestone"] for t in spec["tasks"]] == ["M1", "M1", "M2", "M2"]
    # tên lạ không được gán cho ai; chỉ số phụ thuộc ngoài phạm vi bị bỏ
    assert [t["assignee"] for t in spec["tasks"]] == ["lan@x.local", "bao@x.local", "bao@x.local", None]
    assert [t["depends_on"] for t in spec["tasks"]] == [[], ["T1"], ["T2"], []]
    # hạn mốc không nêu = hạn muộn nhất của công việc (tuần 5); hạn công việc muộn hơn mốc bị thay bằng hạn mốc kèm cảnh báo
    assert spec["milestones"][0]["due"][:10] == "2026-10-12" and spec["milestones"][1]["due"][:10] == "2026-11-30"
    assert spec["tasks"][3]["due"] is None and any(w.startswith("T4: hạn muộn hơn") for w in r["warnings"])
    assert spec["milestones"][0]["goals"] == ["G1"] and spec["milestones"][1]["goals"] == ["G2"]
    assert not any("mục tiêu" in w for w in r["warnings"])  # LLM đã gắn: không cảnh báo "tạm gán"
    assert spec["tasks"][1]["output_paths"] == ["data/clean.csv"]
    assert validate_plan(spec)[0] == []
    # mỗi mục có vị trí đoạn nguồn trỏ đúng vào văn bản
    assert {"G1", "M1", "T1", "AC1"} <= set(r["spans"])
    for code, sp in r["spans"].items():
        assert TABLE_STYLE[sp["start"]:sp["end"]].strip() == sp["text"], code


def test_missing_dates_are_spread_and_warned():
    raw = {"goals": [{"description": "Ứng dụng chạy được", "source_quote": "câu LLM bịa ra"}],
           "milestones": [{"name": n, "due": None, "goal_indexes": [], "source_quote": None} for n in ("Phân tích", "Cài đặt")],
           "tasks": [_task("Viết đặc tả", 0, None), _task("Lập trình", 1, None)]}
    r = assemble(raw, "## Mục tiêu\n- Ứng dụng chạy được\n", START, END, MEMBERS)
    dues = [ms["due"] for ms in r["spec"]["milestones"]]
    assert all(dues) and dues[0] < dues[1] <= END.isoformat()
    assert any("chia đều" in w for w in r["warnings"])
    assert any("chưa có tiêu chí" in w for w in r["warnings"])
    assert "G1" not in r["spans"]  # đoạn trích không có trong đề cương thì không có đoạn nguồn
