FROM python:3.13-slim AS build
WORKDIR /app
RUN pip install --no-cache-dir uv==0.10.9
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --group api --no-dev --no-install-project --no-cache

FROM python:3.13-slim
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
RUN useradd --uid 10001 --create-home portfolio
COPY --from=build /app/.venv .venv
COPY alembic.ini ./
COPY migrations/ migrations/
COPY src/ src/
COPY data/processed/binance_ohlcv.parquet data/processed/
USER portfolio
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn src.api.main:app --host 0.0.0.0 --port 8000"]
