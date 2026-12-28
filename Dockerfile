FROM python:3.12-slim
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache
COPY src ./src
RUN uv sync --locked --no-dev --no-cache
COPY ontology ./ontology
COPY sql ./sql
COPY data/served.duckdb ./data/served.duckdb
CMD ["sh", "-c", "exec .venv/bin/uvicorn text_to_sql.api:from_environment --factory --host 0.0.0.0 --port ${PORT:-8080}"]
