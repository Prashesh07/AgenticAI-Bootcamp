FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.26 /uv /bin/uv

# The environment lives outside /app, so mounting the repo over /app doesn't hide it.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp

WORKDIR /app

# Dependencies first, so a code change doesn't reinstall them. pytest is included for Claude's own tests.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen
COPY . .

EXPOSE 8501
CMD ["uvicorn", "app.server:app", "--host", "0.0.0.0", "--port", "8501"]
