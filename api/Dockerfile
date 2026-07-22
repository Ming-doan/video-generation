FROM python:3.12-slim

# uv for fast, reproducible installs
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_SYSTEM_PYTHON=1

WORKDIR /app

# install runtime deps from the project metadata
COPY pyproject.toml ./
RUN uv pip install --system \
    "fastapi[standard]>=0.115.0" \
    "google-genai>=1.33.0" \
    "pydantic>=2.9.0" \
    "pydantic-settings>=2.5.0" \
    "structlog>=24.4.0" \
    "python-multipart>=0.0.12" \
    "uvicorn[standard]>=0.32.0"

COPY api/ /app/
RUN mkdir -p /app/static

EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
