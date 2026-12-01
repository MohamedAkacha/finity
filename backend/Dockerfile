FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home finity

FROM base AS api
COPY requirements.txt .
RUN pip install --no-cache-dir --default-timeout=300 --retries 10 -r requirements.txt
COPY requirements-pins.txt ./
RUN pip install --no-cache-dir --default-timeout=300 --retries 10 -r requirements-pins.txt
COPY app ./app
USER finity
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]

FROM base AS worker
COPY requirements.txt requirements-worker.txt ./
RUN pip install --no-cache-dir --default-timeout=300 --retries 10 -r requirements-worker.txt
COPY requirements-pins.txt ./
RUN pip install --no-cache-dir --default-timeout=300 --retries 10 -r requirements-pins.txt
COPY app ./app
USER finity
# Download OCR models at build time so the first document is not slow
RUN python -c "from paddleocr import PaddleOCR; PaddleOCR(lang='fr', use_angle_cls=True, show_log=False)" || true
CMD ["celery", "-A", "app.pipeline.tasks", "worker", "-B", "-Q", "documents", "--concurrency=2", "--loglevel=info", "--schedule=/tmp/celerybeat-schedule"]
