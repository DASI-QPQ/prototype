"""Kịch bản đại diện (Yêu cầu 5): phát lại 75 ngày của một đề tài với đồng hồ mô phỏng.

Đề tài "Phân loại văn bản tiếng Việt" – 1 người hướng dẫn, 3 sinh viên, 3 mốc, 6 công việc, 8 tiêu chí.
Các tình huống được dựng có chủ đích (khớp minh họa D3 §7.5 và các quy tắc giám sát):
  S0  Tình huống minh họa D3: Report 1 nói AC1, AC2 xong; mới có bằng chứng cho AC1 -> T1 OS IN_PROGRESS,
      PARTIAL_SUPPORT (Bảng 7.8, 7.9); sau khi có lần chạy kiểm thử đạt -> COMPLETED/SUPPORTED (Bảng 7.10).
  S1  Báo cáo không khớp kho mã: T3 báo accuracy 0.91, results/metrics.csv ghi 0.72 -> REFUTED (MR4, MR8).
  S2  Công việc thiếu sản phẩm: T5 báo hoàn thành, không có Artifact nào -> NO_EVIDENCE (MR2, MR10).
  S3  Bằng chứng mâu thuẫn: báo cáo thực nghiệm (3 bộ dữ liệu) vs biên bản họp (mới chạy 1 bộ) -> CONFLICTING (MR5).
  S4  Bằng chứng thuộc phiên bản cũ: báo cáo thực nghiệm được sửa -> needsRecheck (MR11).
  S5  Tiến triển chưa báo cáo (T2, MR7); hoạt động kho mã tăng nhưng tiến độ có căn cứ không đổi (MR14);
      phụ thuộc chưa xong khi mốc quá hạn (T6 phụ thuộc T5, MR15).
  S6  Dữ liệu ghi nhận muộn: commit train.py xảy ra ngày 30 nhưng được thu ngày 33 -> "như đã biết lúc t"
      khác "trạng thái tại t".

Dữ liệu là mô phỏng: báo cáo, commit và sai lệch được dựng để kiểm thử, không phản ánh công việc thật của người có tên
trong tài khoản mẫu. Đề cương, biên bản họp và tài khoản kho mã chỉ ghi nhãn (“sinh viên A”, sv-a) vì nội dung này được
gửi cho LLM; nhãn ứng với tài khoản nào nằm ở ACCOUNTS.
"""
from __future__ import annotations

import hashlib
import json
import logging
import random
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..components import artifact_collector, pipeline, review, risk_detector, state_builder, trace_linker
from ..components.plan_report_processor import plan, report
from ..components.provenance import Run
from ..core import find_codes, simulated_time

log = logging.getLogger("egrs.seed")
REPO = "demo-lab/vn-text-classify"
DAYS = 75

# Bốn tài khoản của nguyên mẫu. Người đầu là chủ đề tài và người hướng dẫn; ba người sau lần lượt là sinh viên A, B, C.
ACCOUNTS = {
    "an": {"name": "Nguyễn Văn An", "email": "an.nguyen@egrs.local", "role": "supervisor", "login": "gvhd"},
    "qui": {"name": "Bùi Nhật Quí", "email": "qui.bui@egrs.local", "role": "supervisee", "login": "sv-a"},
    "quoc": {"name": "Trần Kiến Quốc", "email": "quoc.tran@egrs.local", "role": "supervisee", "login": "sv-b"},
    "phuc": {"name": "Nguyễn Tấn Phúc", "email": "phuc.nguyen@egrs.local", "role": "supervisee", "login": "sv-c"},
}


def email(key: str) -> str:
    return ACCOUNTS[key]["email"]


def base_day() -> datetime:
    today = datetime.now(timezone.utc).date()
    # ngày cuối của kịch bản là hôm qua -> mọi sự kiện đều ở quá khứ so với đồng hồ thật
    return datetime.combine(today - timedelta(days=DAYS + 1), time(0, 0), tzinfo=timezone.utc)


def D(day: float, hour: float = 9) -> datetime:
    return base_day() + timedelta(days=day, hours=hour)


# ------------------------------------------------------------------ nội dung Artifact
PREPROCESS_V1 = '''"""Tiền xử lý văn bản tiếng Việt cho bài toán phân loại."""
import re


def clean_text(text: str) -> str:
    """Chuẩn hóa văn bản: chữ thường, bỏ ký tự đặc biệt, gộp khoảng trắng."""
    text = text.lower()
    text = re.sub(r"[^\\w\\s]", " ", text)
    return re.sub(r"\\s+", " ", text).strip()


def tokenize(text: str) -> list[str]:
    return clean_text(text).split()
'''

PREPROCESS_V2 = '''"""Tiền xử lý văn bản tiếng Việt cho bài toán phân loại."""
import re
import unicodedata


def clean_text(text: str) -> str:
    """Chuẩn hóa văn bản: Unicode NFC, chữ thường, bỏ ký tự đặc biệt, gộp khoảng trắng."""
    text = unicodedata.normalize("NFC", text).lower()
    text = re.sub(r"[^\\w\\s]", " ", text)
    return re.sub(r"\\s+", " ", text).strip()


def tokenize(text: str) -> list[str]:
    return clean_text(text).split()
'''

TEST_PREPROCESS = '''from src.preprocess import clean_text


def test_clean_text_lowercase():
    assert clean_text("Xin Chào") == "xin chào"


def test_clean_text_punctuation():
    assert clean_text("Tốt!!! quá...") == "tốt quá"


def test_clean_text_unicode():
    # "hoà" dạng tổ hợp và dạng dựng sẵn phải cho cùng kết quả
    assert clean_text("hoa\\u0300") == clean_text("hoà")
'''

TRAIN = '''"""Huấn luyện mô hình cơ sở TF-IDF + Logistic Regression."""
import csv

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score

from src.preprocess import clean_text


def load(path: str):
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return [clean_text(r["text"]) for r in rows], [r["label"] for r in rows]


def train(texts, labels):
    vec = TfidfVectorizer(ngram_range=(1, 2), min_df=2)
    clf = LogisticRegression(max_iter=1000)
    clf.fit(vec.fit_transform(texts), labels)
    return vec, clf


def evaluate(vec, clf, texts, labels) -> dict:
    pred = clf.predict(vec.transform(texts))
    return {"accuracy": accuracy_score(labels, pred), "f1": f1_score(labels, pred, average="macro")}
'''

METRICS = "split,accuracy,f1\ntest,0.72,0.69\n"

REPORT_DOC_V1 = """# Báo cáo thực nghiệm mô hình phân loại văn bản

## Mục tiêu
Đánh giá mô hình cơ sở TF-IDF kết hợp Logistic Regression cho bài toán phân loại văn bản tiếng Việt.

## Kết quả
Báo cáo thực nghiệm trình bày kết quả trên 3 bộ dữ liệu: UIT-VSFC, VLSP 2016 và tập dữ liệu do nhóm tự gán nhãn. Mô hình được huấn luyện trên từng bộ dữ liệu với cùng một cấu hình siêu tham số.

| Bộ dữ liệu | Accuracy | F1 |
|---|---|---|
| UIT-VSFC | 0.86 | 0.83 |
| VLSP 2016 | 0.84 | 0.81 |
| Tập nhóm | 0.88 | 0.85 |

## Thảo luận
Mô hình cơ sở cho kết quả ổn định giữa các bộ dữ liệu.
"""

REPORT_DOC_V2 = REPORT_DOC_V1.replace(
    "với cùng một cấu hình siêu tham số.",
    "với cùng một cấu hình siêu tham số. Số liệu trên VLSP 2016 được cập nhật sau khi chạy lại với cấu hình mới.",
).replace("| VLSP 2016 | 0.84 | 0.81 |", "| VLSP 2016 | 0.80 | 0.77 |")

MINUTES = """# Biên bản họp nhóm tuần 6

Thành phần: giảng viên hướng dẫn, sinh viên A, sinh viên B, sinh viên C.

Về báo cáo thực nghiệm: thực nghiệm mới chạy trên 1 bộ dữ liệu (UIT-VSFC); hai bộ dữ liệu còn lại chưa chạy xong, vì vậy kết quả trên 3 bộ dữ liệu chưa có.

Về mô hình cơ sở: accuracy hiện khoảng 0.72 trên tập kiểm thử, chưa đạt mục tiêu 0.85.

Việc tiếp theo: chạy đủ 3 bộ dữ liệu, thử thêm đặc trưng n-gram ký tự.
"""


def labels_csv(n: int) -> str:
    rnd = random.Random(7)
    words = ["giao diện", "bài giảng", "giảng viên", "tài liệu", "bài tập", "phòng học", "đề thi", "thư viện"]
    adj = ["rất tốt", "khá hay", "chưa rõ ràng", "quá dài", "dễ hiểu", "hơi khó", "hữu ích", "nhàm chán"]
    lab = {"rất tốt": "positive", "khá hay": "positive", "dễ hiểu": "positive", "hữu ích": "positive",
           "chưa rõ ràng": "negative", "quá dài": "negative", "hơi khó": "neutral", "nhàm chán": "negative"}
    rows = ["text,label"]
    for i in range(n):
        a = rnd.choice(adj)
        rows.append(f"\"{rnd.choice(words).capitalize()} {a} (mẫu {i + 1})\",{lab[a]}")
    return "\n".join(rows) + "\n"


def ui_file(i: int) -> tuple[str, str]:
    files = [
        ("ui/index.html", "<!doctype html>\n<html><body>\n<div id=\"app\"></div>\n<script src=\"app.js\"></script>\n</body></html>\n"),
        ("ui/app.js", "function renderForm() {\n  return '<textarea id=\"input\"></textarea><button id=\"go\">Phân loại</button>';\n}\n"),
        ("ui/style.css", "body { font-family: sans-serif; }\n#app { max-width: 720px; margin: auto; }\n"),
        ("ui/app.js", "function renderForm() {\n  return '<textarea id=\"input\"></textarea><button id=\"go\">Phân loại</button>';\n}\n\nfunction showLabel(label) {\n  document.getElementById('out').textContent = label;\n}\n"),
        ("ui/theme.css", ":root { --primary: #0b6e4f; }\n"),
        ("ui/app.js", "function renderForm() {\n  return '<textarea id=\"input\"></textarea><button id=\"go\">Phân loại</button><div id=\"out\"></div>';\n}\n\nfunction showLabel(label) {\n  document.getElementById('out').textContent = label;\n}\n\nfunction mockPredict(text) {\n  return text.length % 2 ? 'positive' : 'negative';\n}\n"),
        ("ui/README.md", "# Giao diện demo\n\nTrang tĩnh, hiện gọi hàm dự đoán giả lập.\n"),
    ]
    return files[i % len(files)]


# ------------------------------------------------------------------ kế hoạch
def plan_spec(start: datetime | None = None) -> dict:
    """start: ngày bắt đầu của đề tài đã phát lại từ trước (mặc định: phát lại hôm nay)."""
    iso = lambda d, h=17: ((start or base_day()) + timedelta(days=d, hours=h)).isoformat()
    return {
        "goals": [
            {"code": "G1", "description": "Mô hình phân loại văn bản tiếng Việt đạt độ chính xác ≥ 0.85", "priority": 1,
             # tiêu chí cấp mục tiêu (GA1): đạt mục tiêu được đo bằng kết quả, không bằng việc xong các công việc
             "criteria": [{"code": "AC9", "description": "Độ chính xác (accuracy) của mô hình trên tập kiểm thử ≥ 0.85",
                           "verification_method": "Đọc results/metrics.csv",
                           "check": {"kind": "metric_threshold", "path": "results/metrics.csv", "metric": "accuracy",
                                     "min": 0.85}}]},
            {"code": "G2", "description": "Có bản demo và tài liệu đặc tả đầy đủ", "priority": 2},
        ],
        "milestones": [
            {"code": "M1", "name": "Chuẩn bị dữ liệu và tiền xử lý", "due": iso(20), "goals": ["G1"], "criteria": []},
            {"code": "M2", "name": "Mô hình cơ sở và thực nghiệm", "due": iso(45), "goals": ["G1"], "criteria": []},
            {"code": "M3", "name": "Demo và tài liệu", "due": iso(70), "goals": ["G2"], "criteria": []},
        ],
        "tasks": [
            {"code": "T1", "title": "Mô-đun tiền xử lý văn bản", "description": "Cài đặt hàm clean_text chuẩn hóa văn bản và kiểm thử đơn vị",
             "milestone": "M1", "assignee": email("qui"), "start": iso(0, 9), "due": iso(20),
             "output_paths": ["src/preprocess.py", "tests/test_preprocess.py"], "depends_on": [],
             "criteria": [
                 {"code": "AC1", "description": "Có hàm clean_text trong src/preprocess.py", "verification_method": "Kiểm tra mã nguồn",
                  "check": {"kind": "symbol_exists", "path": "src/preprocess.py", "symbol": "clean_text"}},
                 {"code": "AC2", "description": "Kiểm thử đơn vị của mô-đun tiền xử lý chạy qua", "verification_method": "Kết quả CI",
                  "check": {"kind": "test_pass", "test": "tests/test_preprocess.py"}},
             ]},
            {"code": "T2", "title": "Thu thập và gán nhãn dữ liệu", "description": "Thu thập nhận xét của sinh viên và gán nhãn cảm xúc",
             "milestone": "M1", "assignee": email("quoc"), "start": iso(0, 9), "due": iso(20), "output_paths": ["data/*"], "depends_on": [],
             "criteria": [
                 {"code": "AC3", "description": "Tập dữ liệu gán nhãn có ít nhất 1000 mẫu", "verification_method": "Đếm số dòng",
                  "check": {"kind": "min_rows", "path": "data/labels.csv", "min": 1000}},
             ]},
            {"code": "T3", "title": "Huấn luyện mô hình cơ sở", "description": "Huấn luyện TF-IDF + Logistic Regression và đánh giá trên tập kiểm thử",
             "milestone": "M2", "assignee": email("qui"), "due": iso(45), "output_paths": ["src/train.py", "results/*"], "depends_on": ["T1", "T2"],
             "criteria": [
                 {"code": "AC4", "description": "Độ chính xác (accuracy) trên tập kiểm thử ≥ 0.85", "verification_method": "Đọc results/metrics.csv",
                  "check": {"kind": "metric_threshold", "path": "results/metrics.csv", "metric": "accuracy", "min": 0.85}},
                 {"code": "AC5", "description": "Có mã huấn luyện src/train.py", "verification_method": "Kiểm tra kho mã",
                  "check": {"kind": "file_exists", "path": "src/train.py"}},
             ]},
            {"code": "T4", "title": "Viết báo cáo thực nghiệm", "description": "Tổng hợp kết quả thực nghiệm của mô hình cơ sở",
             "milestone": "M2", "assignee": email("quoc"), "due": iso(45), "output_paths": [], "depends_on": ["T3"],
             "criteria": [
                 {"code": "AC6", "description": "Báo cáo thực nghiệm trình bày kết quả trên 3 bộ dữ liệu", "verification_method": "Giảng viên đọc báo cáo",
                  "check": None},
             ]},
            {"code": "T5", "title": "Thiết kế API phục vụ mô hình", "description": "Đặc tả REST API cho dịch vụ dự đoán",
             "milestone": "M3", "assignee": email("qui"), "due": iso(70), "output_paths": ["api/*", "docs/api*"], "depends_on": ["T3"],
             "criteria": [
                 {"code": "AC7", "description": "Tài liệu đặc tả API mô tả endpoint dự đoán /predict", "verification_method": "Đọc tài liệu", "check": None},
             ]},
            {"code": "T6", "title": "Xây dựng giao diện demo", "description": "Giao diện web nhập văn bản và hiển thị nhãn dự đoán",
             "milestone": "M3", "assignee": email("phuc"), "due": iso(70), "output_paths": ["ui/*"], "depends_on": ["T5"],
             "criteria": [
                 {"code": "AC8", "description": "Giao diện demo cho phép nhập văn bản và hiển thị nhãn dự đoán từ API", "verification_method": "Chạy thử demo", "check": None},
             ]},
        ],
    }


# ------------------------------------------------------------------ đề cương (nguồn của bản nháp kế hoạch, E10)
def proposal_md(start: datetime | None = None) -> str:
    """Đề cương viết theo lối sinh viên thường viết: có phần bối cảnh và phương pháp (nhiễu), mục tiêu đánh số,
    hai giai đoạn dạng danh sách lồng và giai đoạn cuối dạng bảng. Kế hoạch đúng tương ứng là plan_spec()."""
    f = lambda d: ((start or base_day()) + timedelta(days=d, hours=9)).strftime("%d/%m/%Y")
    return f"""# ĐỀ CƯƠNG ĐỀ TÀI
## Phân loại văn bản tiếng Việt cho hệ thống phản hồi học tập

Sinh viên thực hiện: sinh viên A, sinh viên B, sinh viên C.

## 1. Bối cảnh
Nhà trường thu nhận hàng nghìn nhận xét của sinh viên mỗi học kỳ. Việc đọc thủ công tốn thời gian,
nên cần một mô hình phân loại cảm xúc để tổng hợp phản hồi.

## 2. Mục tiêu
1. Mô hình phân loại văn bản tiếng Việt đạt độ chính xác ≥ 0.85
2. Có bản demo và tài liệu đặc tả đầy đủ

## 3. Phương pháp
Dùng TF-IDF kết hợp Logistic Regression làm mô hình cơ sở, đánh giá bằng độ chính xác trên tập kiểm thử.

## 4. Kế hoạch thực hiện

### Giai đoạn 1: Chuẩn bị dữ liệu và tiền xử lý (hạn {f(20)})
- Mô-đun tiền xử lý văn bản (phụ trách: sinh viên A)
    - Tiêu chí: Có hàm clean_text trong `src/preprocess.py`
    - Tiêu chí: Kiểm thử đơn vị của mô-đun tiền xử lý chạy qua
- Thu thập và gán nhãn dữ liệu (phụ trách: sinh viên B)
    - Tiêu chí: Tập dữ liệu gán nhãn có ít nhất 1000 mẫu

### Giai đoạn 2: Mô hình cơ sở và thực nghiệm (hạn {f(45)})
- Huấn luyện mô hình cơ sở, sau khi có mô-đun tiền xử lý văn bản và dữ liệu gán nhãn (sinh viên A)
    - Nghiệm thu: Độ chính xác (accuracy) trên tập kiểm thử ≥ 0.85
    - Nghiệm thu: Có mã huấn luyện `src/train.py`
- Viết báo cáo thực nghiệm (sinh viên B)
    - Kết quả: Báo cáo thực nghiệm trình bày kết quả trên 3 bộ dữ liệu

### Giai đoạn 3: Demo và tài liệu (hạn {f(70)})

| Công việc | Phụ trách | Tiêu chí nghiệm thu |
|---|---|---|
| Thiết kế API phục vụ mô hình | Sinh viên A | Tài liệu đặc tả API mô tả endpoint dự đoán /predict |
| Xây dựng giao diện demo | Sinh viên C | Giao diện demo cho phép nhập văn bản và hiển thị nhãn dự đoán từ API |

## 5. Tài liệu tham khảo
1. Nguyễn Văn A, Phân tích cảm xúc tiếng Việt, 2023.
"""


# ------------------------------------------------------------------ báo cáo (bản sinh viên đã xem lại)
def _atom(text, code, progress, ctype="progress"):
    return {"text": text, "target_code": code, "reported_progress": progress, "claim_type": ctype,
            "explicit_code": code in find_codes(text)}


REPORTS = [
    {"day": 12, "author": "qui", "period": "Kỳ 1 (ngày 1–14)",
     "content": "Đã hoàn thành mô-đun tiền xử lý: đã cài đặt hàm clean_text và kiểm thử đơn vị đã chạy qua.",
     "claims": [{"text": "Đã hoàn thành mô-đun tiền xử lý: đã cài đặt hàm clean_text và kiểm thử đơn vị đã chạy qua.",
                 "atomic": [_atom("Đã cài đặt hàm clean_text", "AC1", "COMPLETED"),
                            _atom("Kiểm thử đơn vị đã chạy qua", "AC2", "COMPLETED")]}]},
    {"day": 42, "author": "qui", "period": "Kỳ 3 (ngày 29–42)",
     "content": "Đã hoàn thành huấn luyện mô hình cơ sở T3: đã viết mã huấn luyện src/train.py; độ chính xác (accuracy) trên tập kiểm thử đạt 0.91.",
     "claims": [{"text": "Đã hoàn thành huấn luyện mô hình cơ sở T3: đã viết mã huấn luyện src/train.py; độ chính xác (accuracy) trên tập kiểm thử đạt 0.91.",
                 "atomic": [_atom("Đã viết mã huấn luyện src/train.py", "AC5", "COMPLETED"),
                            _atom("Độ chính xác (accuracy) trên tập kiểm thử đạt 0.91", "AC4", "COMPLETED", "result")]}]},
    {"day": 43, "author": "quoc", "period": "Kỳ 3 (ngày 29–42)",
     "content": "Đã hoàn thành viết báo cáo thực nghiệm T4, báo cáo trình bày kết quả trên 3 bộ dữ liệu.",
     "claims": [{"text": "Đã hoàn thành viết báo cáo thực nghiệm T4, báo cáo trình bày kết quả trên 3 bộ dữ liệu.",
                 "atomic": [_atom("Đã hoàn thành viết báo cáo thực nghiệm (T4)", "T4", "COMPLETED"),
                            _atom("Báo cáo trình bày kết quả trên 3 bộ dữ liệu", "AC6", "COMPLETED")]}]},
    {"day": 56, "author": "qui", "period": "Kỳ 4 (ngày 43–56)",
     "content": "Đã hoàn thành thiết kế API phục vụ mô hình T5.\nĐang xây dựng giao diện demo T6.",
     "claims": [{"text": "Đã hoàn thành thiết kế API phục vụ mô hình T5.",
                 "atomic": [_atom("Đã hoàn thành thiết kế API phục vụ mô hình (T5)", "T5", "COMPLETED")]},
                {"text": "Đang xây dựng giao diện demo T6.",
                 "atomic": [_atom("Đang xây dựng giao diện demo (T6)", "T6", "IN_PROGRESS")]}]},
]


# ------------------------------------------------------------------ thực thi
class Scenario:
    def __init__(self, db: Session):
        self.db = db
        self.pid: int | None = None
        self.users: dict[str, m.User] = {}
        self.sha = 0
        self.last_sha = ""
        self.day = 0

    def commit_now(self):
        self.db.commit()

    def _sha(self) -> str:
        self.sha += 1
        self.last_sha = hashlib.sha1(f"egrs-commit-{self.sha}".encode()).hexdigest()
        return self.last_sha

    def git_commit(self, day, hour, who, message, files, recorded_day=None):
        """Một commit trên kho mã; recorded_day > day mô phỏng dữ liệu được thu muộn (hai trục thời gian)."""
        u = self.users[who]
        when = D(day, hour)
        with simulated_time(D(recorded_day, hour) if recorded_day else when):
            run = Run(self.db, self.pid, "C1", "collect_github", attrs={"repo": REPO, "mode": "replay"})
            vs = artifact_collector.ingest_commit(self.db, run, self.pid, "github", REPO, {
                "sha": self._sha(), "message": message, "branch": "main", "author": u.github_login,
                "author_email": u.email, "date": when, "files": files})
            run.finish(None, versions=len(vs))
            pipeline.on_artifacts(self.db, self.pid, vs)
            self.commit_now()
        return vs

    def test_run(self, day, hour, run_id, results, conclusion):
        with simulated_time(D(day, hour)):
            run = Run(self.db, self.pid, "C1", "collect_github", attrs={"repo": REPO, "mode": "replay"})
            vs = artifact_collector.ingest_test_run(self.db, run, self.pid, "github", REPO, {
                "run_id": run_id, "commit": self.last_sha, "workflow": "CI", "conclusion": conclusion,
                "date": D(day, hour), "tests": [{"test": f"tests/test_preprocess.py::{n}", "outcome": o, **({"message": msg} if msg else {})}
                                                 for n, o, msg in results]})
            run.finish(None, versions=len(vs))
            pipeline.on_artifacts(self.db, self.pid, vs)
            self.commit_now()

    def report(self, r):
        with simulated_time(D(r["day"], 16)):
            report.submit_report(self.db, self.pid, self.users[r["author"]].id, r["period"], r["content"], r["claims"])
            pipeline.on_report(self.db, self.pid)
            self.commit_now()

    def tick_until(self, day):
        """Đồng hồ trôi qua từng ngày: ES đổi theo thời gian, đến hạn mốc thì chụp State Snapshot."""
        while self.day < day:
            self.day += 1
            with simulated_time(D(self.day, 8)):
                pipeline.tick(self.db, self.pid)
                self.commit_now()

    def run(self) -> int:
        db = self.db
        self.users = {k: m.User(full_name=a["name"], email=a["email"], role=a["role"], github_login=a["login"])
                      for k, a in ACCOUNTS.items()}
        for u in self.users.values():  # ghi lần lượt để mã tài khoản theo đúng thứ tự khai báo
            db.add(u)
            db.flush()
        owner = self.users["an"]
        p = m.Project(title="Phân loại văn bản tiếng Việt cho hệ thống phản hồi học tập",
                      description="Xây dựng mô hình phân loại cảm xúc nhận xét của sinh viên, kèm API và giao diện demo.",
                      owner_id=owner.id, start_date=D(0, 0), end_date=D(90, 17), created_at=D(0, 8))
        db.add(p)
        db.flush()
        self.pid = p.id
        db.add_all([m.ProjectMember(project_id=p.id, user_id=u.id, role=u.role) for u in self.users.values()])
        # nguồn: kho mã được phát lại từ dữ liệu kịch bản (tương đương GitHub); Google Drive chưa kết nối
        db.add(m.SourceConnection(project_id=p.id, kind="fixture", status="CONNECTED", cursor={},
                                  config={"repo": REPO, "note": "Kho mã mô phỏng – phát lại theo kịch bản"},
                                  last_sync_at=D(DAYS, 8)))
        risk_detector.active_policy(db)
        db.commit()

        self.day = 0
        with simulated_time(D(0, 9)):
            plan.save_plan(db, p.id, plan_spec(), owner.id, "Kế hoạch ban đầu", effective_from=D(0, 0),
                             approved_by=owner.id)
            pipeline.on_plan(db, p.id)
            db.commit()

        self.git_commit(3, 10, "qui", "Khởi tạo cấu trúc dự án", {"README.md": "# vn-text-classify\n\nPhân loại văn bản tiếng Việt.\n"})
        self.tick_until(5)
        self.git_commit(5, 14, "qui", "[T1] Thêm hàm clean_text chuẩn hóa văn bản", {"src/preprocess.py": PREPROCESS_V1})
        self.tick_until(8)
        self.git_commit(8, 11, "quoc", "[T2] Thêm dữ liệu gán nhãn ban đầu (1200 mẫu)", {"data/labels.csv": labels_csv(1200)})
        self.tick_until(10)
        with simulated_time(D(10, 10)):  # giảng viên bác bỏ đề xuất sai: giao diện demo (T6) chưa có sản phẩm nào
            t6 = db.scalar(select(m.Task).where(m.Task.project_id == p.id, m.Task.code == "T6"))
            ac8 = db.scalar(select(m.Criterion).where(m.Criterion.project_id == p.id, m.Criterion.code == "AC8"))
            for lk in db.scalars(select(m.TraceLink).where(m.TraceLink.project_id == p.id, m.TraceLink.status == "PROPOSED")):
                if (lk.target_type, lk.target_id) in (("task", t6.id), ("criterion", ac8.id)):
                    review.review_link(db, lk, owner.id, "reject", "Tệp này không phải sản phẩm của giao diện demo.")
            pipeline.on_link_review(db, p.id)
            db.commit()
        self.tick_until(12)
        self.report(REPORTS[0])
        self.tick_until(21)  # M1 đến hạn -> snapshot milestone_due (tình huống D3 Bảng 7.8)
        self.tick_until(22)
        self.git_commit(22, 10, "qui", "[T1] Thêm kiểm thử đơn vị cho tiền xử lý", {"tests/test_preprocess.py": TEST_PREPROCESS})
        self.test_run(22, 10.5, 101, [("test_clean_text_lowercase", "passed", None),
                                      ("test_clean_text_punctuation", "passed", None),
                                      ("test_clean_text_unicode", "failed", "AssertionError: 'hoà' != 'hoà'")], "failure")
        self.tick_until(25)
        self.git_commit(25, 9, "qui", "[T1] Chuẩn hóa Unicode NFC trong clean_text", {"src/preprocess.py": PREPROCESS_V2})
        self.test_run(25, 9.5, 102, [("test_clean_text_lowercase", "passed", None),
                                     ("test_clean_text_punctuation", "passed", None),
                                     ("test_clean_text_unicode", "passed", None)], "success")
        self.tick_until(27)
        with simulated_time(D(27, 10)):  # giảng viên xác nhận OS của T1
            t1 = db.scalar(select(m.Task).where(m.Task.project_id == p.id, m.Task.code == "T1"))
            s = db.scalar(select(m.State).where(m.State.object_type == "task", m.State.object_id == t1.id,
                                                m.State.perspective == "OS", m.State.valid_to.is_(None)))
            review.review_state(db, s, owner.id, "CONFIRMED", "Đã xem lần chạy CI #102.")
            db.commit()
        # S6: commit ngày 30 nhưng tới ngày 33 mới được thu (đồng bộ trễ)
        self.tick_until(33)
        self.git_commit(30, 15, "qui", "[T3] Thêm mã huấn luyện mô hình cơ sở", {"src/train.py": TRAIN}, recorded_day=33)
        self.tick_until(35)
        self.git_commit(35, 20, "quoc", "Thêm báo cáo thực nghiệm", {"docs/experiment_report.md": REPORT_DOC_V1})
        self.tick_until(40)
        self.git_commit(40, 16, "qui", "[T3] Lưu kết quả đánh giá mô hình cơ sở", {"results/metrics.csv": METRICS})
        self.tick_until(42)
        self.report(REPORTS[1])
        self.tick_until(43)
        self.report(REPORTS[2])
        self.tick_until(44)
        with simulated_time(D(44, 15)):  # S3: giảng viên nộp biên bản họp, khai báo liên kết violates
            run = Run(db, p.id, "C1", "collect_upload", user_id=owner.id)
            v = artifact_collector.ingest_upload(db, run, p.id, user_id=owner.id, role="supervisor", title="bien_ban_hop_tuan_6.md",
                                        type_="meeting_minutes", content=MINUTES, occurred_at=D(44, 11))
            run.finish(None)
            pipeline.on_artifacts(db, p.id, [v], propose=False)
            ac6 = db.scalar(select(m.Criterion).where(m.Criterion.project_id == p.id, m.Criterion.code == "AC6"))
            trace_linker.manual_link(db, p.id, owner.id, v, ("criterion", ac6.id), "violates",
                               "Biên bản họp ghi nhận mới chạy trên 1 bộ dữ liệu", "kết quả trên 3 bộ dữ liệu chưa có")
            pipeline.on_link_review(db, p.id)
            db.commit()
        with simulated_time(D(44, 16)):  # giảng viên xem hàng đợi đề xuất: xác nhận liên kết báo cáo -> AC6
            for lk in db.scalars(select(m.TraceLink).where(m.TraceLink.project_id == p.id, m.TraceLink.status == "PROPOSED",
                                                           m.TraceLink.target_type == "criterion", m.TraceLink.target_id == ac6.id,
                                                           m.TraceLink.link_type == "satisfies")):
                ev = db.get(m.Evidence, lk.source_id)
                if db.get(m.Artifact, ev.artifact_id).uri.endswith("experiment_report.md"):
                    review.review_link(db, lk, owner.id, "confirm", "Đã đọc mục Kết quả của báo cáo.")
                    break
            else:  # LLM không đề xuất: giảng viên tự khai báo, để các tình huống sau không phụ thuộc đầu ra LLM
                rv = db.scalar(select(m.ArtifactVersion).join(m.Artifact, m.Artifact.id == m.ArtifactVersion.artifact_id)
                               .where(m.Artifact.project_id == p.id, m.Artifact.uri.endswith("experiment_report.md"))
                               .order_by(m.ArtifactVersion.id.desc()).limit(1))
                trace_linker.manual_link(db, p.id, owner.id, rv, ("criterion", ac6.id), "satisfies",
                                   "Đã đọc mục Kết quả của báo cáo.", "kết quả trên 3 bộ dữ liệu")
            pipeline.on_link_review(db, p.id)
            db.commit()
        self.tick_until(47)
        with simulated_time(D(47, 10)):  # giảng viên xem xét phát hiện về T3
            t3 = db.scalar(select(m.Task).where(m.Task.project_id == p.id, m.Task.code == "T3"))
            f = db.scalar(select(m.SignalRecord).where(m.SignalRecord.project_id == p.id, m.SignalRecord.object_type == "task",
                                                  m.SignalRecord.object_id == t3.id, m.SignalRecord.risk_flag == "MR4",
                                                  m.SignalRecord.resolved_at.is_(None)))
            if f:
                review.review_signal(db, f, owner.id, "CONFIRMED", "Hẹn trao đổi về số liệu 0.91 so với 0.72.", "DISCUSS")
            db.commit()
        self.tick_until(50)
        with simulated_time(D(50, 10)):
            state_builder.take_snapshot(db, p.id, "on_demand", "Họp giữa kỳ")
            db.commit()
        self.tick_until(56)
        self.report(REPORTS[3])
        # S5: hoạt động kho mã giao diện tăng (T6), S4: báo cáo thực nghiệm được sửa ngày 65
        for i, day in enumerate((57, 59, 61, 63, 66, 68, 71)):
            self.tick_until(day)
            path, content = ui_file(i)
            self.git_commit(day, 21, "phuc", f"[T6] Cập nhật giao diện demo ({path.split('/')[-1]})", {path: content})
            if day == 63:
                self.tick_until(65)
                self.git_commit(65, 22, "quoc", "Cập nhật số liệu báo cáo thực nghiệm", {"docs/experiment_report.md": REPORT_DOC_V2})
        self.tick_until(DAYS)
        with simulated_time(D(DAYS, 8)):
            state_builder.take_snapshot(db, p.id, "periodic", "Kỳ 6")
            db.commit()
        log.info("Đã nạp kịch bản: project %s", p.id)
        return p.id


def seed(db: Session) -> int | None:
    if db.scalar(select(m.Project.id).limit(1)):
        return None
    return Scenario(db).run()


SCENARIO_META = {"repo": REPO, "days": DAYS, "reports": [{k: r[k] for k in ("day", "author", "period", "content")} for r in REPORTS],
                 "expected_claims": [[a for c in r["claims"] for a in c["atomic"]] for r in REPORTS]}


if __name__ == "__main__":
    print(json.dumps(SCENARIO_META, ensure_ascii=False, indent=1))
