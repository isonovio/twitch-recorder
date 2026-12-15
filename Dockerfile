FROM ghcr.io/astral-sh/uv:0.12.23-python3.13-trixie-slim
ENV UV_COMPILE_BYTECODE=1 UV_NO_CACHE=1 UV_PYTHON_DOWNLOADS=0 HOME=/tmp
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY src ./src
RUN uv sync --frozen --no-dev
WORKDIR /recorder
ENTRYPOINT ["uv", "run", "--project=/app", "--no-sync", "recorder"]
