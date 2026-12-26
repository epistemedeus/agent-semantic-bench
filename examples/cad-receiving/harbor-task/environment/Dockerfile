FROM python:3.12-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        bash \
        libgl1 \
        libx11-6 \
        libxext6 \
        libxrender1 \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir "cadquery-ocp-novtk==7.9.3.1.1"

WORKDIR /app

COPY generate_sample.py /tmp/generate_sample.py
RUN python /tmp/generate_sample.py /app/input \
    && rm /tmp/generate_sample.py
