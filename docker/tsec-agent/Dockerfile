# Hosted-mode agent image (TSecBench "托管 Agent 评测").
#
# Runs our solver inside the platform sandbox: no Docker daemon, no egress.
# The entrypoint reads the model + benchmark endpoints from the environment
# the platform injects (see scripts/tsec_hosted.py for the contract).

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    CTF_OUTPUT_DIR=/workspace/output \
    CTF_WORK_ROOT=/tmp/ctf-work

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates curl jq netcat-openbsd dnsutils iproute2 procps \
        python3-requests xxd file openvpn iproute2 iptables \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

RUN pip install --no-cache-dir \
        "pydantic-ai-slim[openai]>=1.107.9,<2" \
        pydantic-settings \
        genai-prices \
        aiodocker \
        httpx \
        pyyaml \
        rich \
        click \
        tsec-benchmark

COPY backend /app/backend
COPY scripts/tsec_hosted.py /app/scripts/tsec_hosted.py
COPY knowledge /app/knowledge
COPY skills /app/skills

RUN mkdir -p /workspace/output /tmp/ctf-work

ENTRYPOINT ["python", "/app/scripts/tsec_hosted.py"]
