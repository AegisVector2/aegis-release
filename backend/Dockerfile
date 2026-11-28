FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    AEGIS_ENV=production

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 aegis \
    && useradd --uid 10001 --gid aegis --no-create-home aegis

COPY main.py models.py ./
COPY services/ ./services/
COPY data/ ./data/

USER 10001:10001
EXPOSE 8000
CMD ["sh", "-c", "exec python -m uvicorn main:app --host 0.0.0.0 --port \"${PORT:-8000}\" --workers 1"]
