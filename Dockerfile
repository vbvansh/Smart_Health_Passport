# The website in one box: the same box runs on a laptop and on the hosting service.
FROM python:3.11-slim

RUN pip install --no-cache-dir uv==0.6.3 && useradd --create-home app
WORKDIR /app

# Libraries first: they change rarely, so later builds can reuse this layer.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --compile-bytecode

COPY passport ./passport
COPY samples ./samples
RUN mkdir /data && chown app /data
USER app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 DATA_FOLDER=/data

# One worker: reading progress is kept in memory, and the free plan has little of it.
CMD ["sh", "-c", "uvicorn passport.web:app --host 0.0.0.0 --port ${PORT:-10000} --workers 1 --no-access-log"]
