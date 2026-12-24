FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN pip install --no-cache-dir pytest==9.2.0

COPY app/ /app/

EXPOSE 8000
CMD ["python3", "-m", "billing_webhook_worker", "--host", "0.0.0.0", "--port", "8000"]
