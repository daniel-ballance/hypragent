SHELL := /usr/bin/env bash
.DEFAULT_GOAL := help

UV ?= uv
PYTEST_ARGS ?=
COMMIT_RANGE ?= origin/main..HEAD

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

hooks: ## Activate repository git hooks (.githooks/commit-msg)
	git config core.hooksPath .githooks
	chmod +x .githooks/commit-msg
	@echo "Git hooks active (core.hooksPath=.githooks)."

##@ Verify & Format
fmt: ## Auto-format Python and Markdown files
	$(UV) run ruff format .
	$(UV) run ruff check --fix .
	$(UV) run rumdl fmt .

test: ## Run pytest suite (override via PYTEST_ARGS="-k ...")
	$(UV) run pytest $(PYTEST_ARGS)

check-commits: ## Verify commit subjects in COMMIT_RANGE follow Conventional Commits
	@set -euo pipefail; \
	range="$(COMMIT_RANGE)"; \
	if ! git rev-parse --verify -q "$${range%%..*}" >/dev/null 2>&1; then \
		range="HEAD"; \
	fi; \
	shas=$$(git rev-list --no-merges "$$range" 2>/dev/null || true); \
	if [ -z "$$shas" ]; then \
		echo "No non-merge commits in $$range."; \
		exit 0; \
	fi; \
	tmp=$$(mktemp); trap 'rm -f "$$tmp"' EXIT; \
	for sha in $$shas; do \
		git show -s --format=%B "$$sha" > "$$tmp"; \
		if ! sh .githooks/commit-msg "$$tmp"; then \
			echo "Commit $$sha failed Conventional Commits check." >&2; \
			exit 1; \
		fi; \
	done; \
	echo "All commits in $$range follow Conventional Commits."

check: ## Run full Stage 1 verification gate
	$(UV) run ruff format --check .
	$(UV) run ruff check .
	$(UV) run ty check
	$(UV) run rumdl check .
	$(UV) run pytest
	$(UV) run hypragent vscode check
	git diff --check
