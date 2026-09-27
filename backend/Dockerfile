# syntax=docker/dockerfile:1.7
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first for layer caching
COPY pyproject.toml ./
RUN mkdir -p ballast mock_services && touch ballast/__init__.py mock_services/__init__.py \
    && pip install ".[dev]" && rm -rf ballast mock_services build *.egg-info

COPY . .
RUN pip install --no-deps . \
    && useradd --create-home --uid 10001 app \
    && mkdir -p /data/documents && chown -R app:app /data /app

USER app
ENV BALLAST_STORAGE_DIR=/data/documents
EXPOSE 8000
CMD ["uvicorn", "ballast.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
