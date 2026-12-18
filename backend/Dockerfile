# The GlassBox API. Build from the repo root: docker build -f backend/Dockerfile .

FROM python:3.12-slim AS packages
RUN python -m venv /venv
COPY requirements.txt .
RUN /venv/bin/pip install --no-cache-dir -r requirements.txt

FROM python:3.12-slim
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN useradd --uid 10001 --no-create-home claimdesk
WORKDIR /app
COPY --from=packages /venv /venv
COPY alembic.ini .
COPY backend backend
# the looks of /database, which opens on this port too
COPY shared shared
# the only folder the app writes to (logs/copilot.jsonl)
RUN mkdir logs && chown claimdesk logs
USER claimdesk
EXPOSE 8000
# the slim image has no curl
HEALTHCHECK --interval=5s --timeout=4s --start-period=20s --retries=6 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"]
# the number of workers comes from WEB_CONCURRENCY
CMD ["gunicorn", "backend.main:app", "-c", "backend/gunicorn.conf.py", "-k", "uvicorn_worker.UvicornWorker", "-b", "0.0.0.0:8000", "--worker-tmp-dir", "/dev/shm", "--no-control-socket", "--access-logfile", "-"]
