PY ?= .venv/bin/python

.PHONY: setup fetch data pack fetch-all all-cases store test run bench verify scale clean

setup:            ## create the virtualenv and install Redline
	uv venv --python 3.12 .venv
	uv pip install --python $(PY) -e ".[dev]"

fetch:            ## download the public source data (about 2.4 GB, resumable)
	$(PY) -m ingest.fetch_cap us f3d
	$(PY) -m ingest.overrulings

data: fetch       ## build the core store: data/redline-us/
	$(PY) bench/pagemap_audit.py
	$(PY) -m ingest.build_store --pack core

pack: fetch       ## build the federal pack: data/packs/redline-federal/
	$(PY) bench/pagemap_audit.py
	$(PY) -m ingest.build_store --pack federal

fetch-all:        ## download every CAP reporter (40,622 volumes, about 3.4 GB gzipped, resumable)
	$(PY) -m ingest.fetch_cap --all
	$(PY) -m ingest.overrulings

all-cases: fetch-all  ## build the all-cases store: data/packs/redline-us-all-hybrid/ (about 17 min, 6.4 GB peak)
	$(PY) bench/pagemap_audit.py
	$(PY) -m ingest.build_store --pack us-all-hybrid
	$(PY) bench/crosscheck_raw.py data/packs/redline-us-all-hybrid

STORE_URL ?= https://github.com/PrinceJha-Qua/Redline/releases/download/store-v1/redline-us-all-hybrid.tar.gz

store:            ## download the prebuilt all-cases store (about 400 MB) instead of building it
	mkdir -p data/packs
	curl -fL --retry 3 "$(STORE_URL)" | tar -xz -C data/packs
	@echo "REDLINE_STORE=data/packs/redline-us-all-hybrid REDLINE_RESEARCH_STORE=data/redline-us make run"

test:
	$(PY) -m pytest -q

run:              ## web app, API and MCP on http://127.0.0.1:8000
	.venv/bin/redline serve

bench:            ## every benchmark, then docs/BENCHMARK.md (downloads the datasets once)
	$(PY) bench/phantom.py eval
	$(PY) bench/phantom.py aux_train
	$(PY) bench/false_alarms.py
	$(PY) bench/wild.py
	$(PY) bench/wild.py replay
	$(PY) bench/report.py

verify:           ## an independent Parquet reimplementation, and mutation testing (needs pyarrow: pip install -e ".[audit]")
	$(PY) bench/crosscheck.py
	$(PY) bench/mutations.py
	$(PY) bench/report.py

scale:            ## time the multi-hop queries on a store
	$(PY) bench/scale.py $(STORE)

clean:
	rm -rf data/scratch
