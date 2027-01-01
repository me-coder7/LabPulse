FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/user \
    PATH="/home/user/.local/bin:${PATH}" \
    HF_HOME=/tmp/hf_cache \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --default-timeout=60 \
    --extra-index-url https://download.pytorch.org/whl/cpu \
    -r requirements.txt

COPY app/ ./app/
COPY src/ ./src/
COPY scripts/ ./scripts/
COPY eval/results.json ./eval/results.json
COPY data/seed_universities.json ./data/seed_universities.json
COPY data/etl_report.json ./data/etl_report.json

RUN useradd -m -u 1000 user \
    && mkdir -p /app/data /tmp/hf_cache \
    && chown -R user:user /app /tmp/hf_cache

USER user

EXPOSE 7860

CMD ["sh", "-c", "python scripts/download_artifacts.py --build-bm25 && streamlit run app/streamlit_app.py --server.port=7860 --server.address=0.0.0.0"]
