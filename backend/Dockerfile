# ==============================================================================
# One Radar — Production Backend Dockerfile (Python 3.12 / FastAPI)
# Multi-stage, unprivileged, hardened runtime container
# ==============================================================================

# --- Stage 1: Build & Wheel Dependencies ---
FROM python:3.12-slim AS builder

WORKDIR /build

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --user -r requirements.txt

# --- Stage 2: Minimal Production Runner ---
FROM python:3.12-slim AS runner

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/home/appuser/.local/bin:$PATH" \
    PORT=3001 \
    ENVIRONMENT=production

# Install minimal runtime library dependencies for PostgreSQL client operations
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    && rm -rf /var/lib/apt/lists/*

# Security: create non-root group and user
RUN groupadd -g 10001 appgroup && \
    useradd -u 10001 -g appgroup -m -s /sbin/nologin appuser

# Copy installed Python site-packages from builder
COPY --from=builder /root/.local /home/appuser/.local

# Copy application source code into /app
COPY backend/main.py backend/config.py ./
COPY backend/core/ ./core/
COPY backend/models/ ./models/
COPY backend/routers/ ./routers/
COPY frontend/public/one-radar.html ./one-radar.html

# Mandatory Rule: Grant full ownership of application directory to non-root user
# before dropping privileges to prevent EACCES errors
RUN chown -R appuser:appgroup /app /home/appuser

USER appuser

EXPOSE 3001

# Native Python healthcheck probe (127.0.0.1 to prevent IPv6 ::1 resolution failures)
HEALTHCHECK --interval=10s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:3001/health', timeout=3)" || exit 1

# Production ASGI server with keepalive and reverse proxy header trust
CMD ["uvicorn", "main:app", \
     "--host", "0.0.0.0", \
     "--port", "3001", \
     "--workers", "2", \
     "--timeout-keep-alive", "65", \
     "--proxy-headers", \
     "--forwarded-allow-ips", "*"]

