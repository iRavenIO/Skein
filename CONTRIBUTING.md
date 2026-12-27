# Contributing

1. You need [uv](https://docs.astral.sh/uv/). Run `uv sync`; it brings Python and the tools.
2. Read [docs/](docs/README.md) first. It is the specification: if the code and a document disagree, the code is wrong.
3. Give each change a test, and never weaken a test to make it pass.
4. Run `make check` before you commit. It runs the formatter, the type check, the import rules and the tests.
5. Write a decision that a reader will ask about into [docs/DECISIONS.md](docs/DECISIONS.md), and a change that a user sees into [CHANGELOG.md](CHANGELOG.md).
6. Lock against public PyPI: `UV_INDEX_URL=https://pypi.org/simple uv lock`.
