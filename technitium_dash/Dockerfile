ARG BUILD_FROM=ghcr.io/home-assistant/amd64-base:3.24
FROM ${BUILD_FROM}

RUN apk add --no-cache python3

ARG BUILD_VERSION=dev
ENV BUILD_VERSION=${BUILD_VERSION} PYTHONUNBUFFERED=1

COPY app/ /app/

# With Watchdog on, Supervisor restarts the add-on when this keeps failing.
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8081/api/health', timeout=5)" || exit 1

# s6 starts CMD with an empty environment; with-contenv restores SUPERVISOR_TOKEN and BUILD_VERSION
CMD ["/usr/bin/with-contenv", "python3", "/app/server.py"]
