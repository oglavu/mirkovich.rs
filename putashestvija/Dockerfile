FROM python:3.14-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATABASE_PATH=/data/putashestvija.sqlite3

RUN mkdir -p /data && chown 10001:10001 /data
COPY app.py .
USER 10001:10001

CMD ["python", "app.py", "serve"]
