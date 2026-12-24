FROM python:3.12-slim

WORKDIR /app

# pytest is needed by the verifier; the hardened tests/test.sh invokes it as: python3 -I -m pytest
RUN pip install --no-cache-dir pytest==8.3.4

COPY workspace/ /app/

RUN pytest -q tests/test_smoke.py
