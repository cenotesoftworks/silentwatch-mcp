FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY silentwatch_mcp ./silentwatch_mcp

RUN pip install --no-cache-dir .

ENTRYPOINT ["python", "-m", "silentwatch_mcp"]
