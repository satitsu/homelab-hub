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
# arp-scan is optional (not in every Alpine release); without it the scan falls back to a ping sweep.
RUN apk add --no-cache iproute2 iputils net-snmp-tools && \
    (apk add --no-cache arp-scan || \
     apk add --no-cache --repository=https://dl-cdn.alpinelinux.org/alpine/edge/community arp-scan || \
     apk add --no-cache --repository=https://dl-cdn.alpinelinux.org/alpine/edge/testing arp-scan || \
     echo "WARNING: arp-scan not available, using ping sweep" >&2)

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
