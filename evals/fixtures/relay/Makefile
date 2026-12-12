.PHONY: check
check:
	uv run ruff format --check .
	uv run ruff check .
	uv run ty check
	uv run deptry src
	uv run vulture
	uv run rumdl check .
	uv run pytest
	git diff --check
	git diff --cached --check
