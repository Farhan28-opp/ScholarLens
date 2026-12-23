FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000 HOST=0.0.0.0 COOKIE_SECURE=1 DATABASE_PATH=/app/data/scholarlens.sqlite3
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && groupadd --gid 10001 appuser && useradd --create-home --uid 10001 --gid 10001 appuser && mkdir -p /app/data && chown appuser:appuser /app/data
COPY --chown=appuser:appuser app.py research.py entrypoint.py ./
COPY --chown=appuser:appuser static ./static
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT','8000')+'/health',timeout=3).read()"
CMD ["python", "entrypoint.py"]
