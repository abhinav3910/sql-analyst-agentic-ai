FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY scripts ./scripts
COPY sample_data ./sample_data
COPY .env.example ./.env.example

EXPOSE 8000

CMD ["python", "scripts/container_start.py"]
