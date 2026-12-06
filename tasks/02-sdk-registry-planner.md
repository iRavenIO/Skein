# Stage 2 · SDK, registry, planner

Result: `skein plan`, `skein check` and `skein list` work on the sample project. Nothing runs yet.

Read first: [docs/16](../docs/16-placement.md), [docs/04](../docs/04-feature-language.md) (all), [docs/05](../docs/05-steps.md), [docs/06](../docs/06-kinds.md), [docs/08](../docs/08-drivers.md), [docs/11 · skein.toml](../docs/11-config-cli-api.md#skeintoml).

---

### T2.1 · Patterns and parameter types

Read: [docs/05 · Parameter types](../docs/05-steps.md#parameter-types).

Build `sdk/patterns.py`:

```python
def compile_pattern(pattern: str) -> CompiledPattern: ...

class CompiledPattern:
    params: tuple[ParamDef, ...]
    def match(self, text: str) -> dict[str, RawArg] | None: ...   # RawArg: literal text, or a Reference
def convert_literal(raw: str, type_name: str) -> object: ...     # raises ValueError
def accepts(type_name: str, python_type: type) -> bool: ...      # may a reference of this output type feed this parameter
```

Details:
- A pattern is fixed words and `{name}` or `{name:type}` parameters. Types: `str` (default), `int`, `float`, `duration`, `list`, `file`, `files`, `json`.
- Matching is against the whole sentence after the keyword. The first letter of the sentence and of the pattern compare without regard to case; everything else is exact, with runs of spaces treated as one space.
- A parameter matches lazily up to the next fixed word of the pattern, or to the end.
- If the sentence has a reference where the pattern has a parameter, the argument is that `Reference` (use `split_literal_and_refs` from T1.4). A reference inside a longer literal (`"MR {input.mr_iid} is ready"`) is a text template: allowed only for `str` parameters, stored as a list of literal parts and references.
- `list` literal: split on commas, strip spaces. `duration` literal: as in T1.5. `file`/`files` literal: a path or glob that must stay inside the project root (checked by the planner, which knows the root).
- `json` accepts only a reference.

Tests: each type; laziness (`comment {text} on {mr:int}` with `on` inside the text must still match by trying the last possible split); case rule; a template; non-matching sentences.

Done when: `uv run pytest tests/unit/sdk -q`

---

### T2.2 · Step base classes and decorators

Read: [docs/05](../docs/05-steps.md) from the top through "Methods".

Build `sdk/step.py`:
- `Retry(attempts, delay, backoff=2.0, max_delay="60s", retry_on=("error", "timeout", "crashed"), unsafe_ok=False)`.
- `File`: wraps a path; `read_text()`, `read_bytes()`, `path`, `name`.
- `Step`: the common base with every field of the Fields table as a class attribute and its default.
- `When`, `Then`, `Wait`, `Watch`: subclasses that set `keyword`, `kind_name` (`"start"`, `"task"`, `"wait"`, `"watch"`), `allowed_methods`, and the defaults of the Fields table (timeouts; `poll`, `check_timeout` on `Wait`; `events`, `blocking`, `only` on `Watch`).
- Decorators `when`, `then`, `wait`, `watch`: `@then(pattern, **fields)` builds a subclass of the base whose main method (`run`, or `check` for `wait`) calls the function, sets `name` to the function name, `description` from the docstring, keeps the function as `.fn`, and returns the class.
- `Step.to_def() -> StepDef` (classmethod): validates and converts.

Details:
- `__init_subclass__` raises `TypeError` when a class defines a method that its base does not allow (for example `check` on a `Then` step) or lacks its required method. This is an error at import time, not a plan problem.
- `description` defaults to the first line of the docstring. A missing description is **not** an import error; `to_def()` leaves it empty and the planner reports it (matrix row 40).
- `name` defaults to the class or function name in snake_case.
- Parameters of the main method that are not in the pattern: allowed only on `When` steps (filled from run inputs, must have defaults) and for `text` (the doc string) and `event` (`Watch`).
- `Step` holds no state between methods; do not add an `__init__` with arguments.

Tests: both forms produce equal `StepDef`s for the same step; method rules; defaults per base class; snake_case naming.

Done when: `uv run pytest tests/unit/sdk -q`

---

### T2.3 · Result helpers, driver contracts, capabilities

Read: [docs/05 · Results and codes](../docs/05-steps.md#results-and-codes), [docs/08](../docs/08-drivers.md).

Build:
- `sdk/result.py`: re-export `Result`; add `Result.fail(message)` (code 1, reason `failed`) and `Result.skip(reason)` (a marker the start kind understands).
- `sdk/driver.py`:
  - `capability(read_only=False, idempotent=False)`: a decorator that marks a method; `read_only=True` implies `idempotent=True`.
  - `Driver`: base class with `env: list[str]`, `store` (set by the worker), and `Driver.contract() -> DriverDef` that walks the MRO and returns the capabilities declared on the **contract** class (the first class in the MRO, from the base, that declares capabilities).
  - `Driver.implements(other_contract) -> bool`.
  - `DriverStore`: `get(key)`, `put(key, value)`, `get_or(key, fn)`, `key(*parts)` (a stable hash); backed by one JSON file per key in a directory given by the worker. Until T3.2 it works on any directory passed to its constructor.
  - `DriverError(message, retryable=True)`: the exception drivers raise.
- `sdk/fakes.py`: `fake(Contract, answers=None, from_yaml=None) -> Driver`, as specified in [docs/08 · Fakes](../docs/08-drivers.md#fakes):
  - the object is an instance of a generated subclass of `Contract`;
  - an answer is a plain value (returned on every call), or a mapping with `$sequence: [..]` (successive calls; the last repeats; an item may itself be `{$raise: ..}`) or `$raise: "message"` (raises `DriverError`);
  - when the capability's return annotation is a dataclass and the answer is a mapping, build the dataclass;
  - a capability with no answer raises `DriverError("no fake answer for <name>")`;
  - `.calls` is a list of `(capability, kwargs)` with positional arguments mapped to names; calls are also appended to `calls.jsonl` in the driver store when one is set;
  - YAML file format: a top-level `answers:` mapping.
- `skein/__init__.py`: export `Skein` (placeholder until T2.10), `When`, `Then`, `Wait`, `Watch`, `when`, `then`, `wait`, `watch`, `Result`, `Retry`, `File`, `Driver`, `capability`.

Details:
- A capability's flags live on the contract. A subclass overriding a capability method inherits the flags and must not redeclare different ones (`TypeError`).
- Return annotations that are dataclasses are recorded in `CapabilityDef.returns`; fakes use them in T3.6.

Tests: contract extraction from an implementation and from a subclass of an implementation; flag inheritance; store round-trip; every answer form of `fake()`; `.calls`.

Done when: `uv run pytest tests/unit/sdk -q` and `make check`.

---

### T2.4 · Kinds: names, keywords, plan-time checks

Read: [docs/06](../docs/06-kinds.md), the Placement, Wait and Retry rows of [docs/04 · Plan checks](../docs/04-feature-language.md#plan-checks).

Build `kinds/base.py`, `start.py`, `task.py`, `scenario.py`, `wait.py`, `watch.py`: one class each with `name`, `keywords` and `check(line, definition, plan)`. `execute` raises `NotImplementedError` until stages 3–7.

| Kind | `keywords` | `check` reports |
|---|---|---|
| start | `("When",)` | a `When` line that is not the first line of the first scenario; non-read-only capabilities |
| task | `("Then",)` | nothing extra |
| wait | `("Wait",)` | a declared capability that is neither read-only nor idempotent |
| watch | `("Watch",)` | a `Watch` line outside Background; `blocking=True` with events other than `step.before`; unknown event names |
| scenario | `("Go to:", "Run", "Each", "Return", "Fail with")` | unknown target scenario |

Details:
- Register the five kinds under the entry point group `skein.kinds` in `pyproject.toml`, as in docs/13.

Tests: each check; `keywords` of all kinds together form the table used in T1.6.

Done when: `uv run pytest tests/unit/kinds -q`

---

### T2.5 · Project configuration

Read: [docs/11 · skein.toml](../docs/11-config-cli-api.md#skeintoml).

Build `env/config.py`: `load_config(root) -> ProjectConfig` (frozen dataclass): `features`, `log_level`, `wait`, `step_sources: tuple[str, ...]`, `drivers: dict[str, DriverBinding(use, env_map, options)]`, `default_needs: tuple[str, ...]`, `executor_order`, `executors: dict[str, ExecutorInstance(name, type, offers, options, tag_settings, store, project)]`, `store_url`, `step_overrides: dict[str, StepOverride(needs, default_needs, timeout, retry)]`, `inputs_env: dict[str, str]`, `config: dict` (nested; dotted keys expanded), `env_defaults: dict[str, str]`.

Details:
- A missing `skein.toml` is a `Problem`, not an exception. Unknown top-level tables are a problem (catches typos).
- Defaults: `features="features/"`, `store_url="file://.runs"`, `log_level="info"`, `wait="block"`, `step_sources=("steps/",)` if that folder exists, one executor instance `local` of type `local` with no offers, `executor_order=("local",)`. An instance's `store` defaults to `"direct"` and `project` to `"mounted"`; V1 accepts only those two values and only a `file://` store (anything else is a problem that says which phase adds it).

Tests: the example file of docs/11 loads into the expected object; defaults; problems.

Done when: `uv run pytest tests/unit/env -q`

---

### T2.6 · Registry

Read: [docs/04 · How a line finds its step](../docs/04-feature-language.md#how-a-line-finds-its-step), [docs/08 · Binding](../docs/08-drivers.md#binding), [docs/07 · Choosing an executor](../docs/07-executors.md#choosing-an-executor).

Build:
- `registry/discover.py`: `load_kinds()` and `load_executors()` from entry points; `load_step_source(entry, root) -> list[StepDef]`.
- `registry/sources.py`: `StepSources`: an ordered list of `(source_name, [StepDef])`; `candidates(keyword)` yields sources in order with only the steps of that keyword.
- `registry/bindings.py`: `resolve_driver(binding, root)`: for `use = "module:Class"` the class; for `use = "fake:<path.yaml>"` with `contract = "module:Class"` a factory that calls `sdk.fakes.fake`.
- `registry/catalog.py`: `catalog(sources, bindings) -> list[dict]` with the fields listed in [docs/11 · What the catalog shows](../docs/11-config-cli-api.md#what-the-catalog-shows).
- `registry/__init__.py`: `Registry(config, root)` that holds kinds, executor types, executor instances (each built from its type and its configuration), step sources and driver bindings, and `keyword_table()`. Apply `step_overrides` to the loaded `StepDef`s by step name; an override for a name that no step has is a problem.

Details:
- A step source entry that ends in `/` or is an existing directory is a **folder**: import every `*.py` in it (not recursive, names not starting with `_`) under a private module name, with the project root on `sys.path` so `drivers.model:CachedModel` and `steps.classify` import. Put this routine in `sdk/loading.py`; the worker uses it too (T6.2). Any other entry is a **distribution name**: read its entry points in group `skein.steps` (each value is a module to import).
- From an imported module, collect every `Step` subclass that defines `pattern` and was defined in that module (so an imported base class is not collected twice).
- Import errors become `Problem`s with the file and the exception text.
- The registry never imports `skein.kinds` or `skein.executors` by name.

Tests: a temporary project with a folder source and a fake distribution (use a temp `sys.path` entry plus monkeypatched `importlib.metadata.entry_points`); order of sources; a broken step file reported as a problem.

Done when: `uv run pytest tests/unit/registry -q`

---

### T2.7 · Planner: match and bind

Build `planner/match.py`, `planner/bind.py`:
- `match_line(line, sources) -> StepDef | Problem`: the algorithm of "How a line finds its step". For a miss, the problem's hint lists the three closest patterns of that keyword (`difflib.get_close_matches` on the sentence against patterns with parameters shown as `{name}`).
- `bind_line(line, step) -> BoundLine | list[Problem]`: turns raw arguments into `Binding`s; converts literals; checks literal types; sets `ref_name` (`As:` or the step's `name`; for `Run`/`Each` lines `As:` or the scenario name in snake_case); fills the doc string into `text`.

Tests: local source shadows a package source; two matches in one source; unknown line with suggestions; literal type errors; `As:`.

Done when: `uv run pytest tests/unit/planner -q`

---

### T2.8 · Planner: graph and data flow

Read: [docs/09 · Where a value comes from](../docs/09-data-and-context.md#where-a-value-comes-from), rules of [docs/03 §2](../docs/03-execution.md#jumps-and-calls).

Build `planner/graph.py`, `planner/dataflow.py`:
- `build_graph(feature, bound_lines) -> Graph`: nodes are lines; edges are: next line, `Go to`, each route, local `On fail`, call and return edges for `Run`/`Each`, and an edge from every line that can fail to the first line of the global handler.
- `definitely_produced(graph, node) -> set[str]` and `possibly_produced(graph, node) -> set[str]`: reference names committed on all paths, and on some path, from the entry to the node. A standard forward data-flow analysis to a fixed point (intersection for "definitely", union for "possibly").
- `check_references(graph, plan) -> list[Problem]`: the Data flow row of the plan checks, including the `?` rule and output-name and type checks against the producer's `outputs`.

Details:
- A `Run "S"` call shares the context: what S commits is produced after the `Run` line. An `Each` line produces only its own `ref_name` (with `results`, `failed`); nothing committed inside a pass is visible after it.
- Inside a pass, `{each.<x>}` is defined for the `Each` variable and for enclosing `Each` variables.
- A failed line commits nothing: on the failure edge out of a line, that line's `ref_name` is not produced.
- In the global handler scenario only `input`, `config`, `run` references and `?` references are accepted (Handlers row).

Tests: producer on every path, on some paths, on none; `?`; call versus `Each` visibility; loops; the handler rule.

Done when: `uv run pytest tests/unit/planner -q`

---

### T2.9 · Planner: the remaining checks

Read: the whole [Plan checks](../docs/04-feature-language.md#plan-checks) table.

Build `planner/checks.py`, one function per row not yet covered: names (duplicates, reserved words), inputs (required inputs = every `{input.x}` plus undefaulted extra parameters of the `When` step), loops (a route or `Go to` whose target can reach the jumping line again must have a cap; routes only, since a bare `Go to:` back is always a problem), calls (the call graph of `Run` and `Each` between scenarios, with jumps followed inside a call, must have no cycle), drivers (bound, implements the capabilities the step declares), environment (declared names resolved; uses a mapping passed in), placement ([docs/16](../docs/16-placement.md): effective tags = project defaults unless the step opted out, plus the step's `needs`, plus `@needs` of feature, scenario and line; the first instance in `order` that offers all of them; merged settings from the instance's `options` and each tag's settings, with a conflict as a problem; record instance, tags, settings and which tags are "accepted, not enforced" on the `BoundLine`), retry (unsafe retry), step description present, kinds (call each kind's `check`).

Build `planner/lock.py`: write and compare `skein.lock` (TOML: feature path → line number → step id and pattern hash).

Details:
- "Safe" for a `BoundLine`: every capability the step declares, looked up in the bound contract, is read-only or idempotent; no drivers means safe.
- The dry-run check is added in T8.3.
- All checks run even when an earlier one found problems, as long as their inputs exist.

Tests: one test per check.

Done when: `uv run pytest tests/unit/planner -q`

---

### T2.10 · API and CLI for plan, check, list

Read: [docs/11 · CLI, Python API](../docs/11-config-cli-api.md#cli).

Build:
- `planner/plan.py`: `plan(feature, registry, inputs, env, config, root) -> tuple[Plan | None, list[Problem]]`.
- `api.py`: `Skein(root=".", env_file=None)` with `plan(path, inputs=None)`, `check(folder=None)`, `catalog()`. `plan()` returns an object with `problems`, `required_inputs`, `lines`.
- `cli.py`: `skein plan <feature> [--input k=v] [--lock]`, `skein check <folder> [--strict]`, `skein list steps|drivers|kinds|executors [--json]`. Exit status 0 or 2. `skein plan` prints, after the lines, a placement table: line, step, executor instance, tags, settings.

Details:
- Until T6.1, environment values come from `os.environ` plus `[env]` defaults; `--env` is added in T6.1.
- Problems print as `path:line:col: message` followed by an indented hint line. All problems of all features are printed before exiting.
- `--strict` adds the import scan of [docs/08](../docs/08-drivers.md#what-the-only-way-out-means-in-v1) (use `ast`, do not import).

Tests: `tests/unit/test_cli_plan.py` driving `cli.main([...])` in-process against a temp project.

Done when:
```console
make check
```

---

### T2.11 · Sample package and planning rows 30–40, 48–50, 58

Read: [docs/12 · What phase 1 builds](../docs/12-testing.md#what-phase-1-builds), [docs/13](../docs/13-project-structure.md).

Build `examples/skein_sample/` as an installable package (added to the dev environment as an editable dependency):

- `skein_sample/drivers.py`, contracts only:
  - `GitLab`: `changed_files(mr) -> list[str]` read-only; `diff(mr) -> str` read-only; `assign_reviewers(mr, users) -> list[str]` idempotent; `post_note(mr, text) -> str` plain.
  - `Model`: `classify(text, labels) -> Classification(label, reason, tokens)`; `score(check) -> Score(value, tokens)`; `judge(text, rubric) -> Verdict(accepted, reason, tokens)`; `propose_fix(checks) -> str`. All read-only. The return types are dataclasses in the same file.
  - `Chat`: `post(channel, text) -> str` plain; `ask_approval(user, key) -> str` idempotent; `approval_state(key) -> str` read-only.
- `skein_sample/steps/`, one file per step, decorator form unless hooks are needed, with the patterns listed in the Keyword table of docs/12. Outputs:
  - `collect` → `files: list[str]`, `diff: File`; `classify` → `risk`, `reason`, code 2 `high_risk`; `list_checks` → `checks: list[str]`; `score` → `value: int`; `sum` → `total: int`; `fix` → `patch: File`; `judge` → `reason`, code 2 `rejected`; `assign` → `reviewers: list[str]`; `comment`, `notify` → none; wait steps as in docs/06; the two watchers.
  - Every step has a description and, where it has outputs and a non-read-only capability, `dry_outputs`.
- `features/`: `route-new-mr.feature`, `readiness.feature` (docs/04), `fix-loop.feature`, `wait-demo.feature`, `failure-demo.feature`.
- `fixtures/gitlab.yaml` (the data of merge request 42), `fixtures/model.yaml`, `fixtures/chat.yaml`, and `skein.toml` binding the three drivers to fakes (`use = "fake:fixtures/gitlab.yaml"`, `contract = "skein_sample.drivers:GitLab"`, and so on), with `[config]` values for every `{config.…}` the features use and `[executors.local] offers = ["network:internal"]`.
- Entry point group `skein.steps` in its `pyproject.toml`.

Tests `tests/features/test_planning.py`: rows 30–40, 48, 49, 50, 58 (two instances of type `local` with different `offers`), each `test_row_NN_...`, using temp copies of the sample project with one thing changed per test. Use `Skein(root).plan(...)` directly until `plan_feature` exists (T3.6).

Done when:
```console
uv run skein check examples/skein_sample/features --strict
uv run skein list steps
uv run pytest tests/features/test_planning.py -q
make check
```
