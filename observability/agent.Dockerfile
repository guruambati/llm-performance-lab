FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ARG AGENT_REF=main
RUN git clone --depth 1 --branch ${AGENT_REF} https://github.com/guruambati/agent-evaluation-platform . \
    && pip install --no-cache-dir -e .
ENV MODEL_LATENCY_MS=20
EXPOSE 8080
# one worker: each worker process keeps its own Prometheus registry
CMD ["uvicorn", "service.app:app", "--host", "0.0.0.0", "--port", "8080"]
