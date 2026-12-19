# Solwise on the always-on server (AWS Lightsail, 2026-10-18). See docs/deploy-lightsail.md.
# One process (Waitress, 8 threads) on 127.0.0.1:5000; the Cloudflare tunnel beside it is the only way in.
FROM python:3.13-slim

# All data lives in /data/Gambit (the code puts its databases under $LOCALAPPDATA/Gambit, as on the PC).
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/src \
    LOCALAPPDATA=/data

# Same pins as pyproject.toml (tests/test_deploy_files.py checks they match).
RUN pip install --no-cache-dir anthropic==2.13.0 cryptography==45.0.7 flask==3.1.3 pypdf==6.20.1 python-docx==1.2.0 stripe==12.5.1 waitress==3.0.2
# Proposal matching (pyproject.toml's "matching" extra, same pins; tests/test_deploy_files.py checks). PyTorch comes
# first from its CPU-only index, so no CUDA packages are installed; the libraries then reuse it.
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.14.0
RUN pip install --no-cache-dir rapidfuzz==4.0.1 sentence-transformers==6.3.0 trafilatura==2.4.0

RUN useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin solwise \
    && mkdir -p /data && chown solwise:solwise /data
WORKDIR /app
COPY run.py ./
COPY src ./src
COPY scripts/setup_semantic_model.py ./scripts/

# The pinned semantic model, set up here on purpose (the weights' sha256 is checked) and outside /data, which the
# server mounts over. Its download cache is removed. At run time it is read offline: nothing is downloaded on import,
# page load or search. GAMBIT_SEMANTIC_PRELOAD reads it once in the background at start, so the first search does not
# wait for it (the log says "semantic ranking ready" or why not); GAMBIT_SEMANTIC=off turns ranking by meaning off.
# After a deploy: docker compose exec app python -m gambit.outreach.proposal_semantic --check (ready, or why not).
RUN HF_HOME=/tmp/hf python scripts/setup_semantic_model.py --data-dir /opt/solwise && rm -rf /tmp/hf
ENV GAMBIT_SEMANTIC_MODEL_ROOT=/opt/solwise \
    GAMBIT_SEMANTIC_PRELOAD=1 \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1

USER solwise
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/healthz', timeout=4)"
CMD ["python", "run.py"]
