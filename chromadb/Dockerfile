FROM chromadb/chroma:latest

# Sostituisce onnxruntime CPU con la versione GPU (CUDA 12.x)
RUN pip uninstall -y onnxruntime && \
    pip install --no-cache-dir onnxruntime-gpu
