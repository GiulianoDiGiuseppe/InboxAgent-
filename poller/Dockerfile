FROM python:3.12-slim

WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv

COPY poller/requirements.txt .
RUN uv pip install --no-cache --system -r requirements.txt

COPY poller/ .
COPY shared/ /app/shared

ENV PYTHONPATH=/app:/app/shared

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080"]
