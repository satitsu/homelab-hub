# ---- Stage 1: Build frontend ----
FROM node:24-alpine AS frontend-build
WORKDIR /build

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

# ---- Stage 2: Production image ----
FROM python:3.14-alpine
WORKDIR /app

# Tools for LAN discovery: ARP/NDP scans, neighbour tables and SNMP polling of switches.
RUN apk add --no-cache iproute2 iputils arp-scan net-snmp-tools

# MAC vendor database (Wireshark manuf). Refresh it by rebuilding the image.
RUN mkdir -p /app/oui && \
    (wget -q -O /app/oui/manuf https://www.wireshark.org/download/automated/data/manuf || \
     echo "WARNING: could not download the MAC vendor database" >&2)
ENV OUI_FILE=/app/oui/manuf

COPY backend/requirements.txt .
RUN --mount=from=ghcr.io/astral-sh/uv,source=/uv,target=/bin/uv \
    uv pip install --system --compile-bytecode --no-cache-dir -r requirements.txt
# bytecode compilation makes startup faster but the image bigger, see: https://docs.astral.sh/uv/pip/compatibility/#bytecode-compilation

COPY backend/ .

# Copy built frontend into Flask static directory
COPY --from=frontend-build /build/dist/ /app/static/

RUN mkdir -p /data

# Make entrypoint script executable and ensure Unix line endings
RUN sed -i 's/\r$//' /app/docker-entrypoint.sh && chmod +x /app/docker-entrypoint.sh

ENV DATABASE_URL=sqlite:////data/homelab-hub.db
ENV FLASK_ENV=production

EXPOSE 8000

ENTRYPOINT ["/app/docker-entrypoint.sh"]
