.PHONY: check fmt

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy src
	uv run mypy tests
	uv run lint-imports
	uv run pytest -q

fmt:
	uv run ruff format .
	uv run ruff check --fix .
