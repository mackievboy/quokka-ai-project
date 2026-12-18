FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt requirements-runtime.txt ./
# 검증 패키지(contracts/)는 requirements.txt가 ./contracts로 설치하므로 설치보다 먼저 복사한다 (#91)
COPY contracts/ ./contracts/
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
