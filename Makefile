SHELL := /usr/bin/env bash
.DEFAULT_GOAL := help

UV ?= uv
PYTEST_ARGS ?=
COMMIT_BASE ?=

.PHONY: help sync hooks fmt test check check-commits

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

check-commits: ## Validate commits since merge-base with target branch
	$(UV) run hypragent commits check --range $(if $(COMMIT_BASE),--base "$(COMMIT_BASE)")

check: ## Run full Stage 1 verification gate
	$(UV) run ruff format --check .
	$(UV) run ruff check .
	$(UV) run ty check
	$(UV) run deptry src
	$(UV) run vulture
	$(UV) run rumdl check .
	$(UV) run pytest
	$(UV) run hypragent vscode check
	$(UV) run hypragent hooks check
	git diff --check
