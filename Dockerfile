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

RUN useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin solwise \
    && mkdir -p /data && chown solwise:solwise /data
WORKDIR /app
COPY run.py ./
COPY src ./src

USER solwise
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/healthz', timeout=4)"
CMD ["python", "run.py"]
