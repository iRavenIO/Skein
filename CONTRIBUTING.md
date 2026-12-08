Set up Python 3.11 or newer and install `uv`, then run `uv sync`.
Read `docs/` and `tasks/README.md` before making changes.
Work on one task at a time, in the order of `tasks/STATUS.md`.
Run the task's acceptance commands and `make check`; never weaken tests.
Record decisions, tick the task, and commit with its task id.
Lock against public PyPI: `UV_INDEX_URL=https://pypi.org/simple uv lock`.
