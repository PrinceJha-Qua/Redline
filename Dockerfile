# Redline as a hosted demo: the same code and the same committed store, read-only.
#   docker build -t redline . && docker run -p 7860:7860 redline     -> http://localhost:7860
# Hugging Face Spaces (Docker) serves port 7860 by default. Set REDLINE_ALLOWED_HOSTS to the public
# host name so MCP over HTTP answers there too, e.g. "you-redline.hf.space,you-redline.hf.space:*".
FROM python:3.12-slim

RUN useradd -m -u 1000 redline
WORKDIR /app
COPY pyproject.toml README.md requirements.lock ./
# The exact versions that were tested, so a rebuild months from now gives the same answers.
# After changing pyproject.toml: uv pip compile pyproject.toml --universal --python-version 3.12 -o requirements.lock
RUN pip install --no-cache-dir -r requirements.lock
COPY redline redline
COPY ingest ingest
RUN pip install --no-cache-dir --no-deps -e .
COPY web web
# data/redline-us.sqlite.xz is committed. The all-cases store, data/redline-us-all.sqlite, is built locally with
# `make all-cases` and included when present.
COPY data data
RUN python -c "from redline.store import Store; Store()"  # unpacks the committed store into the image
RUN chown -R redline /app
USER redline

# Two processes, so one long brief does not hold up everyone else (about 160 MB of memory each).
ENV PORT=7860 REDLINE_HOSTED=1 WEB_CONCURRENCY=2
EXPOSE 7860
HEALTHCHECK --interval=60s --timeout=20s --start-period=60s CMD ["python", "-c", "import os, urllib.request as u; u.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/healthz', timeout=15)"]
# Verdicts from the all-cases store when it is in the image, research tools from the committed store.
CMD ["sh", "-c", "if [ -f /app/data/redline-us-all.sqlite ]; then export REDLINE_STORE=/app/data/redline-us-all.sqlite; fi; exec redline serve --host 0.0.0.0 --port ${PORT}"]
