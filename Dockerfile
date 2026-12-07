FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY samples ./samples

RUN uv sync --locked --no-dev

ENV APP_HOST=0.0.0.0
ENV APP_PORT=8000
ENV DATA_DIR=/app/data
ENV DATABASE_URL=sqlite:////app/data/app.db

EXPOSE 8000

CMD ["uv", "run", "--no-dev", "ai-testcase-generator", "serve"]
