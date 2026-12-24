FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS base

WORKDIR /app
COPY requirements.txt /tmp/requirements.txt
RUN python -m pip install --no-cache-dir --only-binary=:all: --require-hashes -r /tmp/requirements.txt

# Build with --build-arg CORPUS=alternate for the second deterministic dataset.
FROM base AS records
ARG CORPUS=default
COPY app/ /app/
COPY alternate.py /tmp/alternate.py
RUN case "$CORPUS" in default) ;; alternate) python -I /tmp/alternate.py ;; *) exit 2 ;; esac

FROM base
COPY --from=records /app/ /app/
RUN mkdir -p /app/output

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

CMD ["bash"]
