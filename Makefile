# Isobar tasks. `make run` builds the container and runs the sample workload.
IMAGE      ?= isobar
OUT        ?= $(CURDIR)/out
PYTHON     ?= python

.PHONY: run ui test verify bench lint typecheck run-local ui-local test-local clean help

help:
	@echo "make run        build the image and run the sample workload (container)"
	@echo "make ui         start the dashboard at http://localhost:8765 (container)"
	@echo "make test       run the test suite in a container"
	@echo "make verify     run the verification checks in a container"
	@echo "make bench      run the full benchmark in a container, writes bench/results.md"
	@echo "make run-local  run the sample workload with the local Python"
	@echo "make test-local run the test suite with the local Python"
	@echo "make lint       ruff and mypy with the local Python"

run:
	docker build --target runtime -t $(IMAGE) .
	mkdir -p "$(OUT)" && chmod a+rwx "$(OUT)"
	docker run --rm -v "$(OUT):/out" $(IMAGE)

ui:
	docker build --target runtime -t $(IMAGE) .
	docker run --rm -p 8765:8765 $(IMAGE) serve --host 0.0.0.0

ui-local:
	$(PYTHON) -m isobar serve --open

test:
	docker build --target test -t $(IMAGE)-test .
	docker run --rm $(IMAGE)-test

verify:
	docker build --target runtime -t $(IMAGE) .
	docker run --rm $(IMAGE) verify

bench:
	docker build --target runtime -t $(IMAGE) .
	mkdir -p "$(CURDIR)/bench" && chmod a+rwx "$(CURDIR)/bench"
	docker run --rm -v "$(CURDIR)/bench:/out" $(IMAGE) bench --workers 4 --out /out/results.md

run-local:
	$(PYTHON) -m isobar demo --out-dir "$(OUT)"

test-local:
	$(PYTHON) -m pytest -m "not slow"

lint:
	$(PYTHON) -m ruff check src tests scripts
	$(PYTHON) -m mypy src

clean:
	rm -rf out .pytest_cache .mypy_cache .ruff_cache .hypothesis
