# Danh mục tình huống – kết quả đánh giá hai lớp

Sinh tự động bởi `python -m scripts.reseed_and_evaluate --cases`. Kỳ vọng: `backend/app/evaluation/cases_expected.json` (commit trước khi chạy).

## Lớp 1 – tính đúng: 57/57 phép kiểm đạt

| Mã | Nhóm | Tình huống | Đạt | Phát hiện đang mở |
|---|---|---|---|---|
| N1 | Bình thường | Báo cáo hoàn thành, có mã nguồn và kiểm thử đạt | 7/7 | T1:MR1, M1:MR1, G1:MR16 |
| N2 | Bình thường | Chưa tới ngày bắt đầu, chưa có sản phẩm, chưa báo cáo | 5/5 | — |
| N3 | Bình thường | Đang làm đúng tiến độ, báo cáo đang thực hiện | 6/6 | T1:MR6, M1:MR13 |
| TB1 | Thiếu bằng chứng | Công việc làm ngoài các nguồn hệ thống truy cập được | 7/7 | T1:MR2, M1:MR10, T1:MR10, M1:MR2 |
| TB2 | Thiếu bằng chứng | Có mã nguồn của chức năng nhưng chưa có kiểm thử (có mã chưa chắc chạy đúng) | 7/7 | T1:MR3, T1:MR8, M1:MR3, M1:MR8 |
| TB3 | Thiếu bằng chứng | Nguồn dữ liệu lỗi kết nối | 7/7 | M1:MR2, M1:MR10, T1:MR2, T1:MR10 |
| KL1 | Không kết luận được | Tiêu chí định tính: có sản phẩm liên quan nhưng không có cách tự xác lập | 6/6 | T1:MR2, T1:MR8, M1:MR2, M1:MR8 |
| MT1 | Hoàn thành công việc khác đạt mục tiêu | Mọi công việc xong nhưng chỉ số của mục tiêu không đạt | 6/6 | T1:MR1, M1:MR1, G1:MR17 |
| MT2 | Hoàn thành công việc khác đạt mục tiêu | Mọi công việc xong, mục tiêu không có thước đo | 6/6 | T1:MR1, M1:MR1, G1:MR16 |

## Lớp 2 – giá trị phương pháp (sơ bộ)

Câu hỏi: đối tượng đã hoàn thành đúng yêu cầu (hoặc mục tiêu đã đạt) chưa? Hai cách đọc so với sự thật nền: *chỉ đọc báo cáo* (RS) và *EGRS* (OS + kết luận kiểm chứng; ngoài COMPLETED/SUPPORTED và REFUTED là không kết luận).

| Cách đọc | Đúng | Sai | Không kết luận |
|---|---|---|---|
| Chỉ đọc báo cáo | 10 | 8 | 2 |
| EGRS | 9 | 0 | 11 |

- Báo cáo sai có cảnh báo (warning/high): 6/6
- Báo cáo đúng nhưng vẫn bị cảnh báo: 4/9
- Cảnh báo nhầm (phát hiện khẳng định trái sự thật nền): KL1/T1:MR8

| Mục | Đối tượng | Câu hỏi | Sự thật | Chỉ đọc báo cáo | EGRS | Cảnh báo |
|---|---|---|---|---|---|---|
| N1 | T1 | Đã hoàn thành đúng yêu cầu? | có | có (đúng) | có (đúng) | — |
| N2 | T1 | Đã hoàn thành đúng yêu cầu? | không | — (không kết luận) | — (không kết luận) | — |
| N3 | T1 | Đã hoàn thành đúng yêu cầu? | không | không (đúng) | — (không kết luận) | — |
| TB1 | T1 | Đã hoàn thành đúng yêu cầu? | có | có (đúng) | — (không kết luận) | MR10, MR2 |
| TB2 | T1 | Đã hoàn thành đúng yêu cầu? | không | có (sai) | — (không kết luận) | MR3, MR8 |
| TB3 | T1 | Đã hoàn thành đúng yêu cầu? | có | có (đúng) | — (không kết luận) | MR10, MR2 |
| KL1 | T1 | Đã hoàn thành đúng yêu cầu? | có | có (đúng) | — (không kết luận) | MR2, MR8 |
| MT1 | T1 | Đã hoàn thành đúng yêu cầu? | có | có (đúng) | có (đúng) | — |
| MT1 | G1 | Mục tiêu đã đạt? | không | có (sai) | không (đúng) | MR17 |
| MT2 | T1 | Đã hoàn thành đúng yêu cầu? | có | có (đúng) | có (đúng) | — |
| MT2 | G1 | Mục tiêu đã đạt? | không | có (sai) | — (không kết luận) | — |
| S0a | T1 | Đã hoàn thành đúng yêu cầu? | không | có (sai) | — (không kết luận) | MR3, MR8 |
| S0b | T1 | Đã hoàn thành đúng yêu cầu? | có | có (đúng) | có (đúng) | — |
| S1 | T3 | Đã hoàn thành đúng yêu cầu? | không | có (sai) | không (đúng) | MR4, MR8 |
| S3 | T4 | Đã hoàn thành đúng yêu cầu? | không | có (sai) | — (không kết luận) | MR10, MR15, MR5 |
| S4 | T4 | Đã hoàn thành đúng yêu cầu? | không | có (sai) | không (đúng) | MR11, MR15, MR4, MR8 |
| S2 | T5 | Đã hoàn thành đúng yêu cầu? | không | có (sai) | — (không kết luận) | MR10, MR15, MR2 |
| S5 | T6 | Đã hoàn thành đúng yêu cầu? | không | không (đúng) | — (không kết luận) | MR15, MR8, MR9 |
| S7 | T2 | Đã hoàn thành đúng yêu cầu? | có | — (không kết luận) | có (đúng) | — |
| SG | G1 | Mục tiêu đã đạt? | không | không (đúng) | không (đúng) | MR17 |
