FROM oven/bun:1 AS app

WORKDIR /app

COPY frontend/package.json frontend/bun.lock ./
RUN bun install

COPY frontend/ ./

EXPOSE 3000
CMD ["bun", "run", "dev", "--", "--host", "0.0.0.0", "--port", "3000"]

FROM python:3.12-slim AS api

WORKDIR /api

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/main.py backend/config.py ./
COPY backend/core/ ./core/
COPY backend/models/ ./models/
COPY backend/routers/ ./routers/
COPY frontend/public/one-radar.html ./one-radar.html

EXPOSE 3001
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "3001"]
