FROM node:20-slim AS frontend-builder

WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/user \
    PATH="/home/user/.local/bin:${PATH}" \
    HF_HOME=/tmp/hf_cache

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --default-timeout=60 \
    --extra-index-url https://download.pytorch.org/whl/cpu \
    -r requirements.txt

COPY src/ ./src/
COPY scripts/ ./scripts/
COPY eval/results.json ./eval/results.json
COPY data/etl_report.json ./data/etl_report.json
COPY data/seed_universities.json ./data/seed_universities.json
COPY --from=frontend-builder /frontend/dist ./frontend/dist

RUN useradd -m -u 1000 user \
    && mkdir -p /app/data /tmp/hf_cache \
    && chown -R user:user /app /tmp/hf_cache

USER user

EXPOSE 7860

CMD ["sh", "-c", "python scripts/download_artifacts.py --build-bm25 && uvicorn src.api.main:app --host 0.0.0.0 --port 7860"]
