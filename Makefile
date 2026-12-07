.PHONY: check

check:
	uv sync
	uv run skein --version
