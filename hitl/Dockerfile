FROM python:3.12-slim

WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv

COPY hitl/requirements.txt .
RUN uv pip install --no-cache --system -r requirements.txt

COPY hitl/ .
COPY shared/ /app/shared
COPY pipeline/memory/ /app/memory/

ENV PYTHONPATH=/app:/app/shared
ENV PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION=python

EXPOSE 8501

CMD ["streamlit", "run", "app.py", "--server.port=8501", "--server.address=0.0.0.0"]
