# syntax=docker/dockerfile:1
#
# Three stages:
#   web-build  builds the React dashboard into static files
#   api        the leadloop API (FastAPI + uvicorn), also serves web/dist at /
#   dashboard  nginx: serves the dashboard on port 8080 and sends API paths to api

# --- Stage 1: build the dashboard -------------------------------------------
FROM node:22-alpine AS web-build
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# --- Stage 2: the API -------------------------------------------------------
FROM python:3.12-slim AS api
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LEADLOOP_DB=/data/leadloop.db
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY leadloop ./leadloop
COPY examples ./examples
COPY --from=web-build /app/web/dist ./web/dist
RUN pip install --no-cache-dir ".[api]" \
    && useradd --create-home --uid 10001 leadloop \
    && mkdir -p /data \
    && chown -R leadloop:leadloop /data /app
USER leadloop
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["leadloop", "serve", "--host", "0.0.0.0", "--port", "8000"]

# --- Stage 3: the dashboard (nginx) -----------------------------------------
FROM nginx:1.27-alpine AS dashboard
COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=web-build /app/web/dist /usr/share/nginx/html
EXPOSE 8080
