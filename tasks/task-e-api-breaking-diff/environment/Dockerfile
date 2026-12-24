FROM python:3.13-slim

WORKDIR /app

RUN mkdir -p /app/spec_pack /app/output

COPY spec_pack/ /app/spec_pack/

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
