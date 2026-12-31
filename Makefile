PY ?= .venv/bin/python

.PHONY: directory coverage setup fetch data fetch-all all-cases modern-fetch modern extend test run bench verify clean

setup:            ## create the virtualenv and install Redline
	uv venv --python 3.12 .venv
	uv pip install --python $(PY) -e ".[dev]"

fetch:            ## download the public source data (about 2.4 GB, resumable)
	$(PY) -m ingest.fetch_cap us f3d
	$(PY) -m ingest.overrulings

data: fetch       ## build the store of federal cases: data/redline-us.sqlite and the .xz that is in git (about 1 min)
	$(PY) bench/pagemap_audit.py
	$(PY) -m ingest.build_store --pack core
	$(PY) -m ingest.extend_store
	$(PY) -m ingest.renumber
	$(PY) -m ingest.store_file

fetch-all:        ## download every CAP reporter (40,622 volumes, about 3.4 GB gzipped, resumable)
	$(PY) -m ingest.fetch_cap --all
	$(PY) -m ingest.overrulings

all-cases: fetch-all  ## build the store of every case: data/redline-us-all.sqlite (about 10 min after the download)
	$(PY) bench/pagemap_audit.py
	$(PY) -m ingest.build_store --pack all
	$(PY) bench/crosscheck_raw.py data/redline-us-all.sqlite
	$(PY) -m ingest.extend_store --store data/redline-us-all.sqlite
	$(PY) -m ingest.renumber --store data/redline-us-all.sqlite
	@echo "REDLINE_STORE=data/redline-us-all.sqlite make run"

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

EXTEND ?= data/redline-us.sqlite

extend:           ## add the volumes in data/modern to a store: make extend EXTEND=data/redline-us-all.sqlite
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

verify:           ## an independent reimplementation of the two answers verdicts rest on, and mutation testing
	$(PY) bench/crosscheck.py
	$(PY) bench/mutations.py
	$(PY) bench/report.py

clean:
	rm -rf data/scratch
