FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
# T2 local OCR (Phase 2): Tesseract with English + Malay. No Ghostscript/OCRmyPDF needed (see imports/ocr.py).
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-msa \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .
COPY alembic.ini ./
COPY alembic ./alembic
RUN useradd --create-home finsight && mkdir -p /data/uploads && chown finsight /data/uploads && chmod 700 /data/uploads
ENV FINSIGHT_UPLOAD_DIR=/data/uploads
USER finsight
EXPOSE 8000
# migrate (owner role) + seed, then serve. Password must already be set (`finsight set-password`).
CMD ["sh", "-c", "alembic upgrade head && finsight seed && uvicorn finsight.main:app --host 0.0.0.0 --port 8000 --proxy-headers"]
