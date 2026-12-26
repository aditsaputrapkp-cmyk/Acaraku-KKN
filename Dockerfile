FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    ACARAKU_DB=/data/acarakukkn.sqlite3

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --system --gid 10001 acaraku \
    && useradd --system --uid 10001 --gid acaraku --no-create-home acaraku \
    && install -d -o acaraku -g acaraku -m 0750 /data

COPY app.py exports.py manage.py schema.sql ./
COPY data/jadwal.json ./data/jadwal.json
COPY static/ ./static/

USER acaraku
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=4s --start-period=15s \
  CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ['PORT'] + '/healthz', timeout=3).close()"]

CMD ["python", "manage.py", "serve", "--host", "0.0.0.0"]
