.PHONY: format check

# Fix what can be fixed: lint autofixes (ruff check --fix), then formatting.
format:
	uv run ruff check --fix .
	uv run ruff format .

# Exactly what CI runs (.github/workflows/ci.yaml): pass this and CI passes.
# Includes tests/test_catalog.py: every provider must be docs-ready.
check:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy
	uv run pytest -m "not network"
