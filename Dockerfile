FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OMP_NUM_THREADS=2 \
    MKL_NUM_THREADS=2 \
    OPENBLAS_NUM_THREADS=1 \
    TOKENIZERS_PARALLELISM=false \
    HF_HOME=/app/.cache/huggingface \
    VERIDICT_HOST=0.0.0.0 \
    VERIDICT_PORT=8000

RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system veridict \
    && useradd --system --gid veridict --create-home veridict
WORKDIR /app

COPY pyproject.toml uv.lock ./
# Install locked runtime dependencies with CPU-only PyTorch so Linux images
# stay ~1.5 GB instead of pulling ~8 GB of unused CUDA/NVIDIA wheels.
RUN pip install --no-cache-dir uv \
    && uv export --frozen --no-dev --no-hashes --no-emit-project -o /tmp/req.txt \
    && grep -viE '^(torch|triton)([=><! ;]|$)|^(cuda|nvidia)-' /tmp/req.txt > /tmp/req-cpu.txt \
    && uv venv /app/.venv \
    && uv pip install --python /app/.venv/bin/python --no-cache --no-deps -r /tmp/req-cpu.txt \
    && uv pip install --python /app/.venv/bin/python --no-cache --no-deps \
         --index-url https://download.pytorch.org/whl/cpu \
         torch==2.15.0+cpu \
    && rm -rf /tmp/req.txt /tmp/req-cpu.txt \
              /usr/local/lib/python3.13/site-packages/pip* \
              /usr/local/lib/python3.13/ensurepip* \
              /usr/local/bin/pip*

# Optional build-time weight cache so read-only / restricted runtime containers
# do not attempt Hugging Face downloads on first request.
ARG PRELOAD_MODELS=false
RUN mkdir -p /app/.cache/huggingface \
    && if [ "$PRELOAD_MODELS" = "true" ]; then \
         /app/.venv/bin/python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; SentenceTransformer('BAAI/bge-small-en-v1.5'); CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2')"; \
       fi \
    && chown -R veridict:veridict /app/.cache

COPY packages ./packages
COPY services ./services
COPY migrations ./migrations
COPY scripts ./scripts

USER veridict
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"VERIDICT_PORT\", \"8000\")}/health', timeout=3)" || exit 1

CMD ["sh", "-c", "exec /app/.venv/bin/uvicorn services.api.main:app --host ${VERIDICT_HOST:-0.0.0.0} --port ${VERIDICT_PORT:-8000}"]
