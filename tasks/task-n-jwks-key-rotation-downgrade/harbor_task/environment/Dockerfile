FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir pytest==9.2.0

COPY app/ /app/

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONNOUSERSITE=1

EXPOSE 8080

CMD ["python3", "-m", "jwks_receipt_verifier"]
