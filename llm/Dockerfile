FROM python:3.12-slim

WORKDIR /app
COPY requirements-runtime.txt .
RUN python -m pip install --no-cache-dir -r requirements-runtime.txt

# install.txt의 wheel 경로는 vendor 기준이다. 빌드가 끝나면 마운트는 남지 않는다.
RUN --mount=type=bind,source=vendor,target=/vendor \
    cd /vendor && python -m pip install --no-index --require-hashes --no-deps -r install.txt \
    && python -m pip check

COPY app/ ./app/
COPY prompts/ ./prompts/

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
