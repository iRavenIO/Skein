.PHONY: check speed fmt

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy src
	uv run mypy tests
	uv run lint-imports
	uv run pytest -q

speed:
	uv run pytest -q -m speed -rfEP

fmt:
	uv run ruff format .
	uv run ruff check --fix .
