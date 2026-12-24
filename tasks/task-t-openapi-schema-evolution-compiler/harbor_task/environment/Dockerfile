FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

WORKDIR /app

COPY requirements.txt /tmp/requirements.txt
RUN python3 -m pip install --no-cache-dir --only-binary=:all: --require-hashes -r /tmp/requirements.txt

COPY app/ /app/

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONNOUSERSITE=1

CMD ["python3", "-m", "schema_evolution", "--help"]
