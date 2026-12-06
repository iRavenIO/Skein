# Stage 0 · Setup

Result: an installable, empty package with tooling and CI.

Read first: [docs/02](../docs/02-architecture.md), [docs/13](../docs/13-project-structure.md).

---

### T0.1 · Repository skeleton

Build:
- `git init` if the folder is not a repository yet. Default branch `main`.
- `.gitignore`: `.runs/`, `.env`, `.venv/`, `__pycache__/`, `*.egg-info/`, `dist/`, `.mypy_cache/`, `.ruff_cache/`, `.pytest_cache/`.
- `pyproject.toml`:
  - build backend `hatchling`; package in `src/skein`.
  - `name = "skein"`, `version = "0.0.1"`, `requires-python = ">=3.11"`, `license = "Apache-2.0"`.
  - `dependencies = ["PyYAML>=6"]`.
  - dev group: `pytest`, `ruff`, `mypy`, `import-linter`, `types-PyYAML`.
  - `[project.scripts] skein = "skein.cli:main"`.
- `src/skein/__init__.py` with `__version__`.
- `src/skein/cli.py` with a `main()` that prints the version for `skein --version`.
- `CONTRIBUTING.md`: how to set up, `make check`, the rules of `tasks/README.md` in five lines.

Details:
- Use `uv` for the environment (`uv sync`, `uv run`).
- The distribution name `skein` may be taken on PyPI. Do not publish; note it in `docs/DECISIONS.md` as something to check before the first release.

Done when:
```console
uv sync
uv run skein --version
```

---

### T0.2 · Tooling and `make check`

Build:
- `[tool.ruff]`: line length 100; rules `E`, `F`, `I`, `UP`, `B`, `SIM`.
- `[tool.mypy]`: `strict = true` for `src/skein`; `tests` checked without strict.
- `[tool.pytest.ini_options]`: `testpaths = ["tests"]`, marker `smoke`.
- `Makefile`:
  - `check`: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`, `uv run lint-imports`, `uv run pytest -q`.
  - `fmt`: `uv run ruff format .` and `uv run ruff check --fix .`.
- `tests/unit/test_version.py`: one test that imports `skein`.

Done when:
```console
make check
```
(`lint-imports` may be a no-op until T0.3; add the target now.)

---

### T0.3 · Package tree and the import contract

Read: [docs/02 · Modules, The import rule](../docs/02-architecture.md#modules), [docs/13](../docs/13-project-structure.md).

Build:
- Every package and module file named in docs/13 under `src/skein/`, each with a one-line module docstring and nothing else.
- `tests/unit/<module>/__init__.py` for every package.
- `tests/features/`, `tests/smoke/`, `tests/contract/`.
- An import-linter `layers` contract in `pyproject.toml` with exactly these layers, top to bottom:

```text
skein.cli
skein.testing
skein.api
skein.planner | skein.engine
skein.registry
skein.kinds | skein.executors
skein.worker
skein.sdk
skein.language | skein.env | skein.storage
skein.model
```

  (`|` means the modules on that layer are independent: they may not import each other.)

- A second `forbidden` contract: `skein.registry` may not import `skein.kinds` or `skein.executors` (they are below it in the layers, but the registry must load them through entry points only).

Details:
- `skein/__init__.py` re-exports the public names; it is not part of any layer. Keep its imports at module level but exclude `skein` itself from the contracts.

Tests:
- `tests/unit/test_layout.py`: every module path listed in docs/13 can be imported.

Done when:
```console
uv run lint-imports
make check
```

---

### T0.4 · Continuous integration

Build:
- `.github/workflows/ci.yml`: on push and pull request; matrix Python 3.11, 3.12, 3.13 on `ubuntu-latest`; steps: checkout, install `uv`, `uv sync`, `make check`.

Done when:
- The workflow file is valid YAML and `make check` passes locally.
