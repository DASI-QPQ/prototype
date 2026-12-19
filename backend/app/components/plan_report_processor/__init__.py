"""C2 – Plan & Report Processor.

  plan.py      tiếp nhận kế hoạch, kiểm tra ràng buộc, lưu thành phiên bản -> nguồn của ES
  proposal.py  trích kế hoạch từ đề cương bằng LLM (bản nháp, không tự thành kế hoạch)
  report.py    tách báo cáo thành nhận định nguyên tử, lưu báo cáo đã được xem lại -> nguồn của RS
  aliases.py   hợp nhất tên gọi của cùng một mục kế hoạch giữa các nguồn
"""
