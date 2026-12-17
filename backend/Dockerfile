FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATABASE_SSL_ROOT_CERT=/app/certs/prod-ca-2021.crt

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && pip check \
    && python -c "import PIL; from PIL import Image, ImageCms, ImageOps; assert PIL.__version__ == '11.1.0'"
COPY app/ ./app/
COPY certs/ ./certs/
COPY uvicorn-log-config.json ./uvicorn-log-config.json

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--log-config", "/app/uvicorn-log-config.json", "--no-access-log"]
