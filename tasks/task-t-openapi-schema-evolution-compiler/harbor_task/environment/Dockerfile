FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir pytest==9.2.0

COPY app/ /app/

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONNOUSERSITE=1

CMD ["python3", "-m", "schema_evolution", "--help"]
