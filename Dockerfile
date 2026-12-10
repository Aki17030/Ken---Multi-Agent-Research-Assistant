FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_HTTP_TIMEOUT=300 \
    PORT=8000

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY main.py ./

EXPOSE 8000

CMD ["sh", "-c", "uv run --no-sync uvicorn src.server:app --host 0.0.0.0 --port ${PORT:-8000}"]
