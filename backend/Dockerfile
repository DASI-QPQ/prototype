FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY app ./app
COPY alembic ./alembic
COPY alembic.ini .
COPY scripts ./scripts
COPY tests ./tests

EXPOSE 8000
# lần khởi động đầu phát lại kịch bản mẫu khoảng 20–30 giây
HEALTHCHECK --interval=10s --timeout=3s --start-period=180s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')" || exit 1

# Một tiến trình: khóa theo đề tài và bộ đếm nhịp định kỳ nằm trong bộ nhớ tiến trình.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
