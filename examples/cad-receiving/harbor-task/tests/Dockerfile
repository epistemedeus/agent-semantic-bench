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

COPY . /tests/
RUN chmod 755 /tests/test.sh \
    && python /tests/generate_fixtures.py /tests/hidden

WORKDIR /app
