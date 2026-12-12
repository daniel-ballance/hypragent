SHELL := /usr/bin/env bash
.DEFAULT_GOAL := help

UV ?= uv
PYTEST_ARGS ?=
COMMIT_BASE ?=

.PHONY: help sync hooks fmt test hygiene shims tests deps verify live perf gate gate-full check check-commits
.PHONY: check-evals check-evals-full

##@ General
help: ## Show available targets
	@awk 'BEGIN {FS = ":.*##"; printf "\n\033[1mhypragent Makefile\033[0m\n"} \
		/^##@/ { printf "\n\033[1;36m%s\033[0m\n", substr($$0, 5) } \
		/^[a-zA-Z0-9_-]+:.*##/ { printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2 } \
		END { printf "\n" }' $(MAKEFILE_LIST)

##@ Setup
sync: ## Sync Python dependencies with uv
	$(UV) sync

hooks: ## Sync and activate managed git hooks (.githooks/)
	$(UV) run hypragent hooks sync

##@ Verify & Format
fmt: ## Auto-format Python and Markdown files
	$(UV) run ruff format .
	$(UV) run ruff check --fix .
	$(UV) run rumdl fmt .

test: ## Run pytest suite (override via PYTEST_ARGS="-k ...")
	$(UV) run pytest $(PYTEST_ARGS)

hygiene: ## Run Stage 1 architectural hygiene & ratchet check
	$(UV) run hypragent hygiene

shims: ## Audit SHIM() tags and quarantine rules
	$(UV) run hypragent shims

tests: ## Audit test files for sleep sync and source scraping
	$(UV) run hypragent tests

deps: ## Inspect locked dependencies joined against active SHIM() tags
	$(UV) run hypragent deps --offline

verify: ## Run Stage 2 formal verification sync-drift & checker targets
	$(UV) run hypragent verify

live: ## Run Stage 3 deterministic live smoke targets
	$(UV) run hypragent live

perf: ## Run Stage 4 import budgets, bundle caps, and benchmark checks
	$(UV) run hypragent perf

gate: ## Run the unified Stage 1 gate
	$(UV) run hypragent gate

gate-full: ## Run the full Stage 0 -> 4 ordered verification pipeline
	$(UV) run hypragent gate --full

check-commits: ## Validate commits since merge-base with target branch
	$(UV) run hypragent commits check --range $(if $(COMMIT_BASE),--base "$(COMMIT_BASE)")

check: ## Run full Stage 1 verification gate
	$(UV) run hypragent gate

##@ Evaluation harness
check-evals: ## Check the evaluation project using its own lockfile
	$(UV) run --directory evals --locked ruff format --check .
	$(UV) run --directory evals --locked ruff check .
	$(UV) run --directory evals --locked ty check
	$(UV) run --directory evals --locked pytest -ra

check-evals-full: ## Prepare this checkout and include offline sandbox tests (Linux)
	$(UV) run --directory evals --locked heval prepare ..
	$(MAKE) check-evals
