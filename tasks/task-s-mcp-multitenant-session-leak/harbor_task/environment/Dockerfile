FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir pytest==9.0.2

COPY app/ /app/

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

CMD ["python3", "-m", "mcp_multitenant_sse"]
