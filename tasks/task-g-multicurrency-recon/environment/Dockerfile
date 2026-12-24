FROM python:3.13-slim

WORKDIR /app

RUN mkdir -p /app/ledger_pack /app/output

COPY ledger_pack/ /app/ledger_pack/

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
