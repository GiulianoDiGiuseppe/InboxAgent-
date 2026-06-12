FROM nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04

ENV DEBIAN_FRONTEND=noninteractive

# Install Python 3.12 via deadsnakes PPA (not in Ubuntu 22.04 default repos)
RUN apt-get update && \
    apt-get install -y software-properties-common curl ca-certificates && \
    add-apt-repository ppa:deadsnakes/ppa && \
    apt-get update && \
    apt-get install -y python3.12 python3.12-venv python3.12-dev && \
    rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv

WORKDIR /app

# Isolated venv so uv doesn't fight the system Python
RUN uv venv /venv --python /usr/bin/python3.12
ENV VIRTUAL_ENV=/venv \
    PATH="/venv/bin:$PATH"

COPY pipeline/requirements.txt .

# # PyTorch with CUDA 12.4 — must be installed before requirements.txt
# # so uv resolver sees it already satisfied and doesn't pull CPU wheel from PyPI
# RUN uv pip install --no-cache \
#     torch --index-url https://download.pytorch.org/whl/cu124

# Remaining dependencies
RUN uv pip install --no-cache -r requirements.txt

COPY pipeline/ .
COPY shared/ /app/shared
COPY scripts/ /app/scripts
COPY poller/gmail_client.py /app/gmail_client.py
COPY poller/publisher.py /app/publisher.py

RUN mkdir -p /data /attachments

ENV PYTHONPATH=/app:/app/shared:/app/scripts \
    PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION=python

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8081"]
