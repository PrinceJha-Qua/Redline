# Redline as a hosted demo: the same code and the same committed Relate store, read-only.
#   docker build -t redline . && docker run -p 7860:7860 redline     -> http://localhost:7860
# Hugging Face Spaces (Docker) serves port 7860 by default. Set REDLINE_ALLOWED_HOSTS to the public
# host name so MCP over HTTP answers there too, e.g. "you-redline.hf.space,you-redline.hf.space:*".
FROM python:3.12-slim

RUN useradd -m -u 1000 redline
WORKDIR /app
COPY pyproject.toml README.md ./
COPY redline redline
COPY ingest ingest
RUN pip install --no-cache-dir -e .
COPY web web
# data/redline-us is committed; the all-cases store (data/packs/redline-us-all-hybrid) is built locally
# with `make all-cases` and included when present (.dockerignore). `make lookup` turns it into one SQLite file,
# data/lookup/redline-us-all.sqlite, which gives the same verdicts and needs far less memory.
COPY data data
RUN chown -R redline /app
USER redline

ENV PORT=7860 REDLINE_HOSTED=1
EXPOSE 7860
# Verdicts from the all-cases file or store when it is in the image, research tools from the committed core store.
CMD ["sh", "-c", "if [ -f /app/data/lookup/redline-us-all.sqlite ]; then export REDLINE_STORE=/app/data/lookup/redline-us-all.sqlite REDLINE_RESEARCH_STORE=/app/data/redline-us; elif [ -d /app/data/packs/redline-us-all-hybrid ]; then export REDLINE_STORE=/app/data/packs/redline-us-all-hybrid REDLINE_RESEARCH_STORE=/app/data/redline-us; fi; exec redline serve --host 0.0.0.0 --port ${PORT}"]
