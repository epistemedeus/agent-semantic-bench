FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir pytest==8.3.5

COPY data/episodes.json /app/data/episodes.json

CMD ["sleep", "infinity"]
