PY ?= .venv/bin/python

.PHONY: lookup directory coverage setup fetch data pack fetch-all all-cases store modern-fetch modern extend test run bench verify scale clean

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
	$(PY) -m ingest.extend_store --store data/packs/redline-us-all-hybrid

STORE_URL ?= https://github.com/PrinceJha-Qua/Redline/releases/download/store-v1/redline-us-all-hybrid.tar.gz

store:            ## download the prebuilt all-cases store (about 400 MB) instead of building it
	mkdir -p data/packs
	curl -fL --retry 3 "$(STORE_URL)" | tar -xz -C data/packs
	@echo "REDLINE_STORE=data/packs/redline-us-all-hybrid REDLINE_RESEARCH_STORE=data/redline-us make run"

lookup:           ## the all-cases store as one SQLite file for checking briefs: data/lookup/ (about 4 min; needs the store)
	$(PY) -m ingest.lookup
	@echo "REDLINE_STORE=data/lookup/redline-us-all.sqlite make run"

modern-fetch:     ## download CourtListener's bulk data (9 GB of tables, then a 55 GB file read as a stream)
	$(PY) -m ingest.courtlistener fetch
	$(PY) -m ingest.courtlistener clusters
	$(PY) -m ingest.courtlistener opinions

modern: modern-fetch  ## rebuild data/modern/: page maps from 2020 to now (about 3 hours; the results are in git)
	$(PY) -m ingest.attest
	$(PY) -m ingest.modern_maps

directory:        ## the citation directory: data/directory/ (parallel reporters, Westlaw and Lexis numbers, docket numbers)
	$(PY) -m ingest.directory cites
	$(PY) -m ingest.directory build
	$(PY) -m ingest.directory lawsuits

coverage:         ## how much of what courts cite Redline can verify, and the page that says so
	$(PY) bench/coverage.py
	$(PY) scripts/site_coverage.py

EXTEND ?= data/redline-us

extend:           ## add the volumes in data/modern to a store: make extend EXTEND=data/packs/redline-us-all-hybrid
	$(PY) -m ingest.extend_store --store $(EXTEND)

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
