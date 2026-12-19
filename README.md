# EGRS – Nguyên mẫu ĐACN (NV5)

Mô hình thử nghiệm ban đầu của EGRS, đi kèm báo cáo ĐACN. Nguyên mẫu chạy trọn luồng giám sát trên một đề tài mẫu dài 75 ngày và kiểm lại được kết quả đánh giá bằng một lệnh.

Thư mục này tự đủ: không đọc gì từ `egrs-platform/`.

> **Dữ liệu là mô phỏng.** Báo cáo, commit và sai lệch được dựng để kiểm thử. Chúng không phản ánh công việc thật của những người có tên trong tài khoản mẫu.

## Chạy

```powershell
docker compose up -d --build
```

- Giao diện: http://localhost:8081
- API và tài liệu OpenAPI: http://localhost:8001/docs

Lần đầu, backend phát lại kịch bản trong khoảng 20–30 giây. Không cần khóa API.

## Đề tài mẫu và bốn tài khoản

Đề tài “Phân loại văn bản tiếng Việt cho hệ thống phản hồi học tập”, chủ đề tài là Nguyễn Văn An. Chọn tài khoản ở góc trên bên phải, không cần mật khẩu.

| Tài khoản | Vai trò | Công việc trong kịch bản |
|---|---|---|
| Nguyễn Văn An | supervisor, chủ đề tài | Xác nhận liên kết, xem xét phát hiện |
| Bùi Nhật Quí | supervisee | T1, T3, T5 |
| Trần Kiến Quốc | supervisee | T2, T4 |
| Nguyễn Tấn Phúc | supervisee | T6 |

Sinh viên khai được liên kết bằng chứng nhưng liên kết chỉ có hiệu lực sau khi giảng viên xác nhận. Sinh viên cũng không xác nhận hay bác bỏ được phát hiện.

## Ba tình huống đại diện

| Tình huống | Trong kịch bản | Quy tắc | Xem ở |
|---|---|---|---|
| TH1. Báo cáo không khớp kho mã | T3: báo cáo ghi độ chính xác 0,91, tệp kết quả ghi 0,72 | MR4 | Phát hiện → MR4 của T3 |
| TH2. Công việc thiếu sản phẩm | T5: báo đã xong, chưa có sản phẩm nào | MR2 | Phát hiện → MR2 của T5 |
| TH3. Bằng chứng mâu thuẫn | T4, tiêu chí AC6: hai nguồn cho kết quả trái nhau từ ngày 50 | MR5 | Phát hiện → lọc “Đã khép” → MR5 của T4; hoặc Tổng quan → Xem lại theo thời gian |

Ở mỗi phát hiện, nút “Hiện đồ thị” mở chuỗi truy vết về tận đoạn bằng chứng và phiên bản sản phẩm.

## Đánh giá

```powershell
docker compose exec backend python -m scripts.reseed_and_evaluate --cases
```

Lệnh xóa dữ liệu hiện có, phát lại kịch bản rồi so với kỳ vọng định trước:

| Bộ kiểm | Kết quả |
|---|---|
| Kịch bản 75 ngày, nhóm E1–E11 | 108/108 |
| Danh mục 9 tình huống bổ sung | 57/57 |

Kết quả chi tiết nằm ở [docs/minh-chung/data/](docs/minh-chung/data/danh-muc-tinh-huong.md). Trang **Đánh giá** trên giao diện chấm dữ liệu đang có, nên số phép kiểm đạt giảm sau khi bạn xác nhận liên kết hoặc nộp thêm báo cáo. Bấm “Phát lại kịch bản mẫu” ở trang Đề tài để về trạng thái đầu.

Các con số này cho biết hệ thống làm đúng thiết kế trên dữ liệu dựng sẵn. Chúng không đo hiệu quả khi dùng với đề tài thật.

## 12 thành phần

Mỗi thành phần là một mô-đun trong `backend/app/components/`; mã C1–C12 cũng là mã ghi trong dữ liệu nguồn gốc.

| Báo cáo | Thành phần | Mô-đun |
|---|---|---|
| TP1 / C1 | Artifact Collector | `artifact_collector.py` |
| TP2 / C2 | Plan & Report Processor | `plan_report_processor/` |
| TP3 / C3 | Artifact Indexer | `artifact_indexer.py` |
| TP4 / C4 | Artifact Retriever | `artifact_retriever.py` |
| TP5 / C5 | Trace Linker | `trace_linker.py`, `locate.py` |
| TP6 / C6 | Claim Verifier | `claim_verifier.py` |
| TP7 / C7 | State Builder | `state_rules.py` (quy tắc thuần), `state_builder.py` |
| TP8 / C8 | State Analyzer | `state_analyzer.py` |
| TP9 / C9 | Risk Detector | `risk_detector.py` |
| TP10 / C10 | Action Generator | `action_generator.py` |
| TP11 / C11 | Review Interface | `review.py`, `app/api/`, `frontend/` |
| TP12 / C12 | Provenance & History Store | `provenance.py`, `app/api/trace.py` |

`pipeline.py` gọi các thành phần theo thứ tự khi có sản phẩm, báo cáo hoặc xem xét mới.

## LLM

LLM chỉ gợi ý ở năm bước: tách báo cáo thành nhận định, đọc đề cương, mô tả sản phẩm, đề xuất liên kết và diễn giải phát hiện. Trạng thái và phát hiện luôn do quy tắc xác định.

- Dữ liệu mẫu dùng đầu ra thật của DeepSeek, ghi sẵn trong `backend/app/llm/recordings/`. Nội dung đã gửi chỉ ghi “sinh viên A, B, C”, không có họ tên hay email.
- Nội dung mới nhập cần khóa: đặt `DEEPSEEK_API_KEY` trong tệp `.env` cạnh `docker-compose.yml`. Khi đó nội dung được gửi tới DeepSeek.
- Không có khóa thì vẫn nộp được báo cáo bằng cách tự nhập nhận định.

## Chạy khi phát triển

Cần Python 3.12, Node 22 và PostgreSQL có pgvector.

```powershell
docker run -d --name egrs-nv5-dev-db -e POSTGRES_USER=egrs -e POSTGRES_PASSWORD=egrs -e POSTGRES_DB=egrs_nv5 -p 55433:5432 pgvector/pgvector:pg16
```

```powershell
cd backend; python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt
```

```powershell
$env:DATABASE_URL="postgresql+psycopg://egrs:egrs@localhost:55433/egrs_nv5"; .\.venv\Scripts\python -m uvicorn app.main:app --port 8001
```

```powershell
cd frontend; npm ci; npm run dev
```

Kiểm thử: `.\.venv\Scripts\python -m pytest` trong `backend/` (bỏ qua các ca cần CSDL nếu không kết nối được PostgreSQL), `npx playwright test` trong `frontend/` khi Docker đang chạy. E2E phát lại kịch bản, tức là xóa dữ liệu hiện có.

## So với bản đầy đủ

Nguyên mẫu không có: đăng nhập, quản lý thành viên, kết nối GitHub và Google Drive, thông báo và email, sửa hoặc duyệt kế hoạch trên giao diện. Những phần này nằm ở [egrs-platform/](../egrs-platform/README.md).
