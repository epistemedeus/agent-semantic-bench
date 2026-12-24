FROM python:3.13-slim

WORKDIR /app

RUN mkdir -p /app/case_pack /app/output

COPY case_pack/ /app/case_pack/

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
