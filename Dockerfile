FROM python:3.12.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY server/requirements.txt /app/server/requirements.txt
RUN pip install --no-cache-dir -r server/requirements.txt \
    && mkdir -p /var/lib/vitaai \
    && chown 10001:10001 /var/lib/vitaai
COPY server/requirements-worker.txt /app/server/requirements-worker.txt
RUN pip install --no-cache-dir -r server/requirements-worker.txt
RUN apt-get update \
    && apt-get install -y --no-install-recommends poppler-utils=22.12.0-2+deb12u3 \
       tesseract-ocr=5.3.0-2 tesseract-ocr-eng=1:4.1.0-2 fonts-dejavu-core=2.37-6 \
    && rm -rf /var/lib/apt/lists/*
COPY alembic.ini .
COPY server/__init__.py server/main.py server/celery_app.py ./server/
COPY server/foundation/*.py ./server/foundation/
COPY server/migrations/env.py ./server/migrations/
COPY server/migrations/versions/*.py ./server/migrations/versions/
USER 10001:10001
CMD ["python", "-m", "uvicorn", "server.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers", "--no-access-log"]
