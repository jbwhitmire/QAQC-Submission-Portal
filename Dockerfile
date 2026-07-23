# QAQC Form Validator — container image for Google Cloud Run
FROM python:3.13-slim

# System libs pdfplumber/Pillow need at runtime
RUN apt-get update && apt-get install -y --no-install-recommends \
        libjpeg62-turbo zlib1g \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# App code + test-page definitions
COPY qaqc/ ./qaqc/
COPY definitions/ ./definitions/

# Cloud Run injects PORT (default 8080). gunicorn serves the Flask app factory.
# 2 workers keep memory modest; 180s timeout covers large multi-page PDFs.
ENV PORT=8080
EXPOSE 8080
CMD exec gunicorn --bind :$PORT --workers 2 --threads 4 --timeout 180 \
    "qaqc.web:create_app()"
