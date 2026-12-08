# Decisions

Every problem found in the first design (the V1 whiteboard), the decision that removes it, and where the decision is written down. Numbers match the review.

## A · Contradictions that broke the design

| # | Problem | Decision | Where |
|---|---|---|---|
| 1 | Fakes subclassed real drivers, but the core may not contain real drivers and they arrive in phase 2. | A driver is split into a **contract** (capabilities, no I/O) and **implementations**. The core ships a generic `fake(Contract, …)` and no fake of any system. Phase 1 uses sample contracts in `examples/skein_sample`. | [08](08-drivers.md), [12](12-testing.md) |
| 2 | "Imports point down only" was broken by the planner calling kinds and the registry loading kinds and executors. `env`, `storage`, `worker` had no place. | Protocols (`Kind`, `Executor`, `Runtime`) live in `model/`. Kinds and executors are loaded through entry points, never imported statically. Seven layers, every module placed, enforced by import-linter. | [02](02-architecture.md) |
| 3 | The controller code disagreed with the flowchart: a failure without a route went on to the next line, `cleanup` was missing on success, routes were handled twice. | One loop over a frame stack. One module, `decide.py`, owns routes, loop caps and handlers. The charts and the pseudocode are written from the same rules. | [03](03-execution.md) |
| 4 | Outputs were keyed by step name, so one step on two lines overwrote itself, and scenario results could collide with step names. | Outputs are keyed by a **reference name** that is unique per feature. `As:` sets it. Scenarios and steps share the namespace and duplicates are a plan problem. | [04](04-feature-language.md#references), [09](09-data-and-context.md) |

## B · Behaviour that was undefined

| # | Problem | Decision | Where |
|---|---|---|---|
| 5 | A jump out of a scenario that was reached through `Run`. | A jump stays in the current frame. When the scenario it lands in ends, control returns to the caller. | [03](03-execution.md#jumps-and-calls) |
| 6 | Fan-out (`for each`): order, parallelism, a failing pass, what a pass returns. | V1 runs passes one after another, in item order. The first failure fails the line; `Keep going` runs all. A pass returns a value with `Return`. | [04](04-feature-language.md#rules-of-the-language), [09](09-data-and-context.md#branches) |
| 7 | The run status after a handled failure, and a failure inside the handler. | Two handlers with two meanings: local `On fail go to:` is recovery and does not fail the run; the global one in Background is reporting and the run always ends failed. The global handler runs at most once. | [03](03-execution.md#4-deciding-what-is-next) |
| 8 | Wait: "at most 2 h" against a 5 min timeout; no poll interval; nobody to call `resume`. | For a `Wait` line `Timeout` is the total deadline. `poll` and `check_timeout` are fields. A `Wait` step may declare only read-only or idempotent capabilities. `--wait block` or `exit`; exit status 3 means paused; a scheduled `skein resume --paused` continues runs until the server exists. | [03](03-execution.md#6-waiting) |
| 9 | Resume after a crash in the middle of a step; context versions of branches. | The journal is the source of truth. Safe steps run again; steps that are not safe fail with reason `interrupted`. Frames have ids, so every branch has its own versions. | [03](03-execution.md#7-resume), [09](09-data-and-context.md#the-journal) |
| 10 | One `{}` syntax for parameters and for references; no order between inputs, settings and outputs; references to outputs that a path did not produce. | Parameters exist only in Python patterns. In a feature `{}` always reads, from a named place: `input.`, `config.`, `each.`, `run.`, or a reference name. The planner checks data flow on the scenario graph; `?` marks a value that may be missing. Steps no longer read the context: everything is a parameter. | [04](04-feature-language.md#references), [09](09-data-and-context.md#where-a-value-comes-from) |
| 11 | `--dry-run`, the start step's matching, sync and async watchers, hooks after a timeout kill. | Dry run executes read-only steps and uses declared `dry_outputs` for the rest. A `When` step is a normal job that returns ok or `Result.skip`. Watchers declare `events` and `blocking`. Every hook is its own job. | [03](03-execution.md#8-dry-run), [06](06-kinds.md), [05](05-steps.md#methods) |

## C · Weaknesses against the project's own goal

| # | Problem | Decision | Where |
|---|---|---|---|
| 12 | With a large step library, patterns from unrelated packages collide; precedence was by name while matching is by pattern. | Only the step sources listed in `[use] steps` are considered, in that order, and matching is by pattern only. An installed but unlisted package has no effect. `skein.lock` records which step answers each line. | [04](04-feature-language.md#how-a-line-finds-its-step) |
| 13 | A step had no description, so neither people nor AI agents had a catalog to read. | `description` is required; `params` and `examples` are fields. `skein list`, `describe` and `catalog` print the full contract of every step. | [05](05-steps.md#fields), [11](11-config-cli-api.md#what-the-catalog-shows) |
| 14 | "Drivers are the only way out" was not enforced; driver state did not survive a subprocess per step; one instance per driver. | Stated honestly: capabilities and credentials are enforced, raw I/O is not until the Docker executor. Drivers get a run-scoped store on disk. Drivers are bound by name in `skein.toml`, several bindings per contract, `With` picks one per line. | [08](08-drivers.md) |
| 15 | Outputs and inputs reached the disk unmasked; nothing said that model output is data and not syntax. | The worker masks secret values in outputs, logs and the driver store. References bind by value; control positions are fixed text; routes compare with literals. | [10](10-security.md) |
| 16 | The budget watcher had no data: metrics were in `Result` but not in the context. | Steps report metrics with `ctx.metrics.add`; the engine keeps totals in `RunContext.metrics`; watchers read them. | [09](09-data-and-context.md), [06](06-kinds.md#watch-steps) |

## D · Small things

| # | Problem | Decision |
|---|---|---|
| 17a | "Exit 2" meant both a step outcome and an invalid plan. | Two words: **step code** (0, 1, declared 2–99) and **exit status** (0–4). |
| 17b | The start step used an undeclared code 3. | A `When` step returns ok or `Result.skip`. No special code. |
| 17c | The "Open questions" were already answered. | They are rules now: a skipped run exits 0; hooks cannot change results; the timeout default is on the base classes. |

## New problems found while redesigning

| Problem | Decision | Where |
|---|---|---|
| A test passes fake driver **objects**, but a step ran in a subprocess. Objects cannot cross a process. | A second executor, `inline`, calls the same worker function in-process. Tests use it; smoke tests cover the subprocess. | [07](07-executors.md) |
| A step that read `ctx.value("classify.reason")` had a dependency the feature file did not show and the planner could not check. | Removed. A step gets data only through parameters. | [05](05-steps.md#what-ctx-offers) |
| Artifacts were a second namespace next to outputs, shared by all branches. | A file is an output of type `File`, stored in the folder of the execution that wrote it. | [05](05-steps.md#output-types) |
| A deliberate `Result.fail` was retried like a network error. | Retry covers errors, timeouts and crashes. A returned failure is retried only on request. | [05](05-steps.md#retry) |
| A line-level `Retry` could make a step that is not safe run twice. | A plan problem unless the step itself allows it. | [04](04-feature-language.md#plan-checks) |
| `[packages]` in `skein.toml` duplicated the project's dependency file. | Removed. Skein installs nothing. | [11](11-config-cli-api.md) |
| Resuming a run after the feature changed. | The plan hash is in the journal; resume refuses without `--force`. | [09](09-data-and-context.md#the-journal) |

## What changed for someone who read the first design

| First design | This design |
|---|---|
| `{repo}`, `{mr.iid}` | `{input.repo}`, `{input.mr_iid}` |
| `{team.channel}` | `{config.team.channel}` |
| `Run "S" for each check in {list}` and `{check}` | `Each check in {list} run "S"` and `{each.check}` |
| a line may start with any word; `Given/When/Then` ignored | every line starts with a keyword that picks the kind |
| `kind = "wait"` on the step | `@wait(...)`, or a class that inherits from `Wait` |
| a class as the main form, `@step` as shorthand | the keyword decorator as the main form, a class when needed |
| `Observe every step`, `Check the budget before each step` | `Watch every step`, `Watch the budget before each step` |
| `On 2 go to:` | still valid; `On high_risk go to:` preferred |
| `On 1 go to:` | `On fail go to:` under the line |
| `On sum.total < 60 go to:` | `On total < 60 go to:` (a route tests its own step) |
| `Wait for …, at most 2 h` | `Timeout 2 h` as a sub-line |
| `When run by hand` | no `When` line |
| `{s.results}`: outputs of the last step of each pass | `Return {ref}` in the scenario; `results` is the list of returned values |
| `ctx.value("a.b")`, `ctx.artifact("x")` | parameters; `File` outputs |
| `override = True`, lookup by name over three levels | `[use] steps` order; lookup by pattern |
| `FakeGitLab(GitLab)` in the core | `fake(GitLab, …)` from any contract |
| `[packages]` in `skein.toml` | the project's own dependency file |
| `.runs/…/context/NNN.json` per version | `journal.jsonl` plus the latest snapshot per frame |

## Found in the failure and portability review

Asked of every part: what if it dies, and does it still work when a job runs on another machine?

| Problem | Decision | Where |
|---|---|---|
| A scenario could call itself through `Run` and grow the frame stack without end. | Recursive calls are a plan problem. | [04](04-feature-language.md#plan-checks) |
| "A kind never raises" was only a promise; a bug in a kind would kill the run with exit 4. | The controller guards every `execute`: an exception becomes a failed line. | [03](03-execution.md#9-the-controller), [15](15-failure-modes.md) |
| A step's outputs had no size limit and all end up in the engine's memory. | `max_output_bytes`, default 1 MiB; larger data is a `File`. | [05](05-steps.md#results-and-codes) |
| A permanent driver error (a 404) was retried like a network glitch. | `DriverError(retryable=False)` is never retried. | [08](08-drivers.md#errors) |
| A gate or watcher that dies was not specified. | A gate that gives no answer vetoes the line (fail closed). An async watcher that dies is logged and ignored, and is killed at its timeout. | [06](06-kinds.md#watch-steps) |
| Two engines could work on one run (a scheduled `resume --paused` overlapping). | A lock file per run. | [09](09-data-and-context.md#the-journal) |
| A full disk could let the engine run a job it had not journaled. | Write-ahead journal; a failed write stops the engine. | [09](09-data-and-context.md#the-journal) |
| After an engine crash, a job that had already finished was treated as unknown; a step that is not safe became `interrupted` for nothing. | Resume first looks for the attempt's `result.json`, then asks the executor to find the running job, and only then decides by safe or not. | [03](03-execution.md#7-resume) |
| A job held absolute paths, so it only made sense on the engine's machine. | Every path in a job is relative to the project root or the run root; the executor tells the worker where they are. | [07](07-executors.md#the-step-job) |
| Renaming an environment variable for a second driver binding was done by the local executor, so no other executor could do it. | `job.env` maps the name the step sees to the name to read; the worker applies it. | [07](07-executors.md#the-step-job) |
| Temporal and Argo retry by themselves; a step that is not safe could run twice. | An executor guarantees at most one run per submitted job and never retries. Jobs have a stable `job_id`, steps get `ctx.idempotency_key`. | [07](07-executors.md#what-an-executor-must-guarantee) |
| A container could have another version of a step than the one that was planned. | `step_hash` in the job; the worker refuses a mismatch. | [07](07-executors.md#the-step-job) |
| Hooks, gates and wait polls are jobs: cheap as subprocesses, expensive as pods. | Stated as a cost. The executor order keeps light jobs on the local executor; heavy lines ask for a container with `@needs`. | [07](07-executors.md#the-cost-of-everything-is-a-job) |
| Airflow as a per-job executor. | Called a poor fit. Airflow, Argo and Temporal are mainly targets for compiling a `Plan`; the fixed graph and capped loops make that possible. A spike on the target is part of phases 4 and 5. | [07](07-executors.md#handing-over-the-driving) |

## Placement and data: one contract for every backend

The goal: an author knows steps and features, never the infrastructure. Full text in [16](16-placement.md).

| Question | Decision |
|---|---|
| How does an author say what a step needs? | Tags only. No numbers, images, queues or clusters in steps or features. |
| Where do CPU, memory and GPU counts live? | In the settings of a tag on each executor instance. A `local` instance may offer a tag without enforcing it; that is a promise by the platform owner and `skein plan` says so. |
| Two Argo clusters, internal and external? | Executor **instances**: named, configured uses of a type, each with the tags it offers. Any number per type. |
| Default tags and changing a packaged step? | `[needs] default` for the project; a `[steps.<name>]` table for placement and limits; a subclass for behaviour. |
| How do inputs, outputs and files move between places? | Through one run store. A job lists every file it reads and writes only in its own folder, so a worker can fetch exactly what it needs. |
| Each backend passes data differently (Temporal payloads, Argo parameters and artifacts, Airflow XComs). | Skein uses none of them. A backend gets a job id and the store's address. Their channels are small and their own advice for large data is object storage with references. |
| Where do watchers run on Argo, on Temporal? | Events come from whoever drives the run, not from where a step runs. A watcher is a job placed by its own tags. Watching a live process is the platform's tooling, not a watcher. |
| Moving steps between clusters? | Two instances and a store both reach. Temporal does this natively with task queues; Argo needs one instance per cluster. |
| One container for most steps, a separate one for a few? | Run the engine in the container with a `local` instance; a `docker` instance offers `isolated` or `gpu`. |
| Earlier answer corrected | A Temporal job is one standalone activity started by the engine, not a one-activity workflow. |

## Settled after review

| Question | Decision |
|---|---|
| The license. | Apache License 2.0, for the core and for every step and driver package. |
| How a line and a step relate to a kind. | Every line starts with a keyword. Each kind owns its keywords. A step belongs to a keyword (`When`, `Then`, `Wait`, `Watch`) and never names a kind. Patterns compete only inside one keyword. See [06](06-kinds.md#keyword-base-class-kind). |
| How a step is written. | Like its line reads: a decorator named after the keyword on a function (`@then("comment {text} on {mr:int}")`). A class that inherits from the keyword's base class is used only when the step has several methods (hooks, or `begin` and `check`). Both forms build the same step. See [05](05-steps.md). |
| Fan-out. | Passes run one after another. A parallel form is not planned for now. |
| The whiteboard. | Retired. These Markdown files with Mermaid charts are the only design source. |
| Tracking untrusted values in the engine. | Out of scope. Skein is a workflow system: it guarantees that data cannot change the shape of a workflow. Judging the content of a value is the job of a step, using the drivers it declares. |

## Version 0.2.0: settings, services and the other repositories

| Question | Decision | Where |
|---|---|---|
| Where do real drivers and steps live? | In two repositories beside the core: `skein-drivers` (the `files` and `model` driver packages) and `skein-steps` (the `data` and `ai` step packages). The core ships none. They are Apache 2.0 licensed, like the core. | [14](14-roadmap.md) |
| How is a driver configured? | A `Config(Settings)` schema on the implementation. Values per binding from `config/drivers/<binding>.yaml`, then `SKEIN_<ADDRESS>`, then the default; otherwise a plan problem. The file wins over the environment. | [17](17-settings-and-services.md#settings) |
| Where do secrets come from? | Only from the environment. A secret in a YAML file is `C004`. Jobs carry the variable name, never the value. | [17](17-settings-and-services.md#resolution) |
| Are settings part of the plan? | No. They are resolved at start and on resume, like the environment; changing them never needs `--force`. | [17](17-settings-and-services.md#when-they-are-resolved-and-how-they-reach-the-driver) |
| Is the log a driver? | No. Config, log and metrics are core services, injected into steps (`ctx`) and drivers (`self`). A driver never calls another driver. | [17](17-settings-and-services.md) |
| What does a run log? | One JSONL file per run at `logs/<feature>/<run_id>.jsonl`, one `step.jsonl` per job. Base fields say where each record came from; user fields go under `fields`. The engine is the only writer of the run log. | [17](17-settings-and-services.md#the-log-service) |
| How does a step read a large file? | The `files` driver streams items (`rows`); chunking is the step's job. Parquet and Excel are not supported; there is no path restriction. | skein-drivers `docs/files.md` |
| Is a model call safe? | Its capabilities are `idempotent`, not `read_only`: safe to retry and re-run, and skipped by a dry run, which would otherwise spend money. | skein-drivers `docs/model.md` |
| How do packages stay compatible with the core? | One interface number, `skein.INTERFACE` (0 today). Every step and driver package declares `SKEIN_INTERFACE`; the major version of the core and of every package equals it. A breaking change moves everything to the next major version together; mixing is refused (`R008`). | [18](18-interface-and-packages.md) |
| How is a package checked, and where are its docs? | `skein lint` checks the interface rules `L001`–`L026`; `skein docs` generates one wiki page per driver and step into `wiki/`, and `--check` fails CI when a page is stale. Both run in every step and driver repository's CI. | [18](18-interface-and-packages.md#the-checks-in-ci) |

## Version 0.1.2: large sources

Discussed in Dec 2026 from a first proposal (AI defaults: large files by reference, very many files, stated resources). Full text: [19](19-large-sources.md).

| Question | Decision | Where |
|---|---|---|
| What may `Each` iterate over? | The keyword stays `Each`, no new kind. Its source is a list (as before), a `Rows` value (an indexed list file) or a `File` (any file, in bytes). | [19](19-large-sources.md#each) |
| Is the size of a pass hidden? | No. Over rows, `In batches of <n>` is required; over bytes, `In chunks of <size>` is required. A pass is at least one job, so the author must see it. | [19](19-large-sources.md#the-rules) |
| Which files are lists? | CSV, TSV, JSONL, JSON, YAML and text lines, read through an index of row offsets built by one read. Everything else (video, images, binaries, files that do not parse) is read in byte ranges. Meaningful pieces (video by keyframe) come from a step that writes a list. | [19](19-large-sources.md#two-kinds-of-large-source) |
| Who reads the data? | Only the `files` driver, inside a step. The engine does arithmetic on counts and sizes and may `stat` and `clone`; it never reads. | [19](19-large-sources.md#the-rules) |
| How is a source kept from changing under a run? | No operating-system lock. The run reads a snapshot in the run store: a copy-on-write clone where the file system has one (Btrfs, XFS, APFS), a copy for list files written during indexing, and for large binaries without a free clone a size and modification-time check on every read. On S3 (next version): the version id or the ETag is pinned. | [19](19-large-sources.md#the-rules) |
| Multi-line CSV records? | Not supported; indexing fails at the record. | [19](19-large-sources.md#the-rules) |
| What does a pass return? | Something small. `results` of every `Each` is capped at `max_output_bytes`; large values are files. | [19](19-large-sources.md#the-rules) |
| Do data files have to be `file` parameters? | Yes, so the planner lists them in `job.inputs` and a remote worker gets them. Steps write into `ctx.workdir`, not into the project. | [19](19-large-sources.md#the-rules) |
| S3? | The design is ready now (sources are strings that can become URIs); `S3Files` comes in a later version, after 0.2.0. | [19](19-large-sources.md#remote-storage-s3) |

## Still open

What [19](19-large-sources.md#not-in-this-version) lists under "Not in this version": `range` as a source, passes in parallel, multi-line CSV records, Parquet, Excel and compressed files, re-indexing a changed file, S3.

## Decisions made during implementation

Added while building V1. One row per decision.

| Question | Decision | Task |
|---|---|---|
| Is the `skein` distribution name available on PyPI? | Keep the specified name locally. Check availability before release; do not publish during V1. | T0.1 |
| How can T0.1 run `make check` before T0.2 adds the check tooling? | Start with a bootstrap target that runs T0.1's acceptance commands. T0.2 replaces it with every required quality check. | T0.1 |
| Which package index does `uv.lock` record? | Public PyPI (`https://pypi.org/simple`), so the lock installs on any machine. Regenerate it with `uv lock --no-config --default-index https://pypi.org/simple` if a machine-wide uv config points elsewhere. | T0.1 |
| Ruff also formats code blocks inside Markdown, which would rewrite the spec. | Ruff excludes `*.md`; it checks and formats Python files only. | T0.2 |
| `lint-imports` fails with no contracts before T0.3. | Add one contract that holds already: `skein` must not import `pytest`. T0.3 adds the layer contracts. | T0.2 |
| How are test packages named so that `tests/unit/<module>/` does not clash between folders? | `tests/` and `tests/unit/` have `__init__.py`; every test module has a unique dotted name. | T0.3 |
| `Each` and `Return` in the feature model need `Reference`, which T1.2 builds. | Define `Reference` in `model/plan.py` in T1.1; T1.2 adds the other plan classes. | T1.1 |
| When does `to_json` add a `"type"` key? | Only for a value whose declared type is a union of two or more dataclasses (such as `Control` or a route condition). | T1.1 |
| `plan.py` needs `Line`, and `feature.py` needs `Reference`: an import cycle. | `Reference`, `Literal`, `Template` and `Binding` live in `model/binding.py`; `model/plan.py` re-exports them. `Reference` moved there from `plan.py`. | T1.2 |
| `Outcome.paused()` is a constructor, so `outcome.paused` cannot also be a flag. | `Outcome` has `status` plus `is_ok`, `is_failed`, `is_paused`; the controller tests `outcome.is_paused`. | T1.2 |
| What does `Kind.execute` receive? | The `BoundLine` (it carries the `Line`), because the kind needs the step id and bindings. `Kind.check` still gets the `Line`. | T1.2 |
| Which version does an `Each` branch start at? | Version 1; versions count commits within one frame. | T1.2 |
| What happens to a line with a tab or odd indentation? | It is reported (`S001`, `S002`) and left out of the lexer output, so no wrong nesting level reaches the parser. | T1.3 |
| How do reference syntax errors come back, when `find_references(text)` returns a list? | `find_references` returns only well-formed references; `check_references(text, location)` returns the `SyntaxProblem`s. | T1.4 |
| Is a one-part reference such as `{input}` or `{classify}` valid? | No. A reference needs a namespace and a path, or a reference name and an output. | T1.4 |
| Where are step lines of Background that are not `Watch` caught? | The parser stores every Background step line in `watch_lines`; the kinds (T2.4) report the wrong placement. | T1.5 |
| Is `Keep going` under a line that is not `Each` a syntax problem? | Yes (`S033`): the `Each` shape is fixed text, so the parser can see it. | T1.5 |
| `parser.py` passes 300 lines. | Fixed shapes (controls, conditions, literals, durations) live in `language/keywords.py`; the parser keeps the structure walk (about 430 lines). | T1.5 |
| How does lazy matching handle a fixed word inside text before a typed argument? | First try numeric and duration shapes so regex backtracking finds a valid later split. Keep an untyped fallback so invalid literals reach the planner's parameter checks. | T2.1 |
| Pattern types need `File` before T2.2. | Build the small `File` value in `sdk/step.py` now; T2.2 reuses it. File literals become `File`; files literals remain glob strings until the planner checks and expands them inside the project root. | T2.1 |
| What does `accepts` check for list types? | Check the container type here. The planner and worker check element types when they have output annotations or values. Both numeric parameters accept numeric references, but not booleans. | T2.1 |
| How are step signatures checked without an import cycle with `File`? | Step validation imports pattern helpers when called, after the keyword bases exist. Output type-name conversion lives in `sdk/patterns.py` to keep `sdk/step.py` near 300 lines. | T2.2 |
| How does the planner know a step opted out of project-default tags? | Add `default_needs` to `StepDef` and copy it from the step class. | T2.2 |
| When is a missing main method an import error? | Validate concrete classes that have a pattern. Keyword base classes have no pattern and need no main method; subclasses may inherit the main method. | T2.2 |
| How is a skipped start result represented? | Add a `skipped` boolean to `Result`, leaving failure reasons unchanged. `Result.skip` returns code 0 and the explanation as its message. | T2.3 |
| How are arbitrary driver-store keys kept inside their directory? | Hash each key into a file name. Write values through an atomic replacement; cached JSON null is distinct from a missing file. | T2.3 |
| How does `load_config` return problems while returning `ProjectConfig`? | The frozen configuration includes a `problems` tuple. Invalid settings collect problems instead of raising. | T2.5 |
| Config examples use `2m`, while feature durations use `min`. | Configuration accepts both `m` and `min`; feature-language durations remain unchanged. | T2.5 |
| How does a registry built before T3.3 hold executor instances? | `executors/base.py` has `BaseExecutor(config)`; `local` and `inline` are registered types whose job methods arrive in stages 3 and 6. | T2.6 |
| Two projects in one process may both have a top-level `drivers` or `steps` module. | Loading a project symbol drops cached top-level modules that came from another project root before importing. | T2.6 |
| How does a fake binding know its contract? | `DriverBinding` keeps the `contract` key from `skein.toml`; `resolve_driver` imports it and builds the fake from the YAML file. | T2.6 |
| How are file and duration literals stored in a JSON plan? | Store file paths as strings and durations as seconds. Parameter types on the resolved step tell the runtime how to rebuild `File` and `timedelta` values. Root-aware file checks and glob expansion belong to planning, not the root-independent `bind_line`. | T2.7 |
| How does binding handle built-in controls? | `bind_line` accepts no step for controls. `Run` and `Each` get the scenario's snake_case reference name unless `As:` overrides it; other controls produce no reference name. | T2.7 |
| `check_references` needs the resolved steps, which neither `build_graph` nor `Plan` carries. | `planner/dataflow.py` defines `PlanInfo(feature, steps)`, the feature plus step id to `StepDef`. The planner builds it in T2.10. | T2.8 |
| What does the reference name of a `Run` line produce? | Nothing of its own: the call shares the context, so what the called scenario commits is readable after the line. An `Each` name produces `results` and `failed`. | T2.8 |
| A failed line commits nothing, so no path to the global handler produces a value, which would reject even a `?` reference. | In the handler scenario an optional reference skips the path check and keeps the output check. A reference that is not optional stays the Handlers problem. | T2.8 |
| Where are `{each.x}` and `{run....}` references checked? | With data flow: `each` against the loop variables of the frames that can reach the line, `run` against `id`, `failure.step`, `failure.reason` and `failure.message`. | T2.8 |
| Return edges would merge two call sites of one scenario and spread values between them. | The graph keeps the return edges; the analysis ignores them and folds a call in as a summary of what that scenario commits, computed once per scenario. | T2.8 |
| The plan checks say required inputs include the extra parameters of the `When` step, but T2.2 requires those to have defaults. | `required_inputs` lists them, so `skein plan` shows every name a run can set. Only a `{input.x}` reference without a value is a problem. | T2.9 |
| How does the planner know that an instance offers a tag without enforcing it? | `BaseExecutor.enforces` lists the tags a type acts on. It is empty for `local` and `inline`, so their tags are reported as accepted, not enforced. | T2.9 |
| A tag line that is not `@needs:<tag>`, such as `@gpu`. | A placement problem that says to write `@needs:gpu`. `@needs:` is the only tag form the language defines. | T2.9 |
| Where is "safe" decided for a line? | In `resolve_drivers`, together with the driver checks: every declared capability of the bound contract must be read-only or idempotent. An unbound driver or a missing capability makes the line not safe. | T2.9 |
| What does `skein.lock` look like? | TOML: a table per feature path, a key per line number, `{ step = "<id>", hash = "<pattern hash>" }`. The hash covers the keyword and the pattern. Writing one feature keeps the entries of the others. | T2.9 |
| How does the CLI find a project when given a feature or folder? | Use the nearest ancestor containing `skein.toml`; otherwise use the working directory. `list` uses the working directory's project. | T2.10 |
| Can `check` validate features without run inputs? | Yes. It reports all planning problems except missing run input values. `plan` still reports missing values and lists the required input names. | T2.10 |
| Where do strict import scanning and root-aware file checks live? | In `planner/validation.py`, keeping `checks.py` from growing further. File globs expand in sorted order to project-relative paths; paths and matched symlinks must stay inside the root. | T2.10 |
| How are lock entries keyed from the API? | Use the feature path relative to the project root when possible. `plan --lock` writes only valid plans; `check` compares existing entries and reports unreadable lock files. | T2.10 |
| The notification pattern in docs/12 omitted the `about` clause used by docs/04. Both variants would match the complete sentence and conflict. | Use the complete `notify the channel {channel} about {text}` pattern and update docs/12. | T2.11 |
| The readiness example's `fix` step collides with scenario `Fix`. | Add `As: fix_patch` to the example, sample feature and golden fixture. Keep the shared-name check unchanged. | T2.11 |
| Fixed-word sample patterns do not supply a merge request to assignment or checks and patch data to fix and judge. | Keep these steps explicitly scripted: assignment targets sample merge request 42 with generated reviewers; fix requests a scripted patch with an empty check list; judge uses sample text and the doc-string rubric. Do not read hidden run context data. | T2.11 |
| T2.11's acceptance commands list steps from the repository root. | Add a root `skein.toml` that selects the sample distribution and its fake fixtures. The sample keeps its standalone configuration too. | T2.11 |
| Matrix row 32 says the local step runs, but stage 2 runs nothing. | Verify the resolved local step id here. Add actual inline execution when stage 3 builds the engine. | T2.11 |
| Layout paths must be relative, but snapshots and locks need a store. | `RunLayout` accepts an optional `store`; its default opens `.runs/<run_id>`. All path methods return run-relative strings. `Journal` accepts an optional store too; a standalone path uses a directory store rooted at its parent. | T3.1 |
| How does append continue after a crash left a partial final journal line? | Reading ignores only an unterminated tail. Appending removes that tail before writing the next complete, sequential record. Corrupt complete records raise `JournalError`. | T3.1 |
| How do stale-lock contenders avoid removing a new owner's lock? | Hold a nonblocking POSIX advisory lock on the lock inode, check it still matches the path, and rewrite a dead owner's PID in place. First creation still uses `O_CREAT` and `O_EXCL`. | T3.1 |
| The worker needs `max_output_bytes`, a folder source and a per-phase log path, but `StepJob` had no options field. | Add `StepJob.options` with an empty default. It carries limits and relative `step_source` and `logdir` paths. | T3.2 |
| What marks a `check` that returns false without treating it as a success? | Add a serialisable `Result.pending` boolean, false by default. A pending check commits no outputs; the wait kind uses the marker. | T3.2 |
| Which step fields enter the worker contract hash? | Hash the step definition except source identity and project-overridable scheduling fields. `sdk/contract.py` supplies the same hash function for planning jobs and checking workers. | T3.2 |
| How do watchers receive a frozen snapshot? | Wrap snapshot mappings as read-only proxies, sequences as tuples, and expose fields through a read-only run view. Ordinary steps receive no run view. | T3.2 |
| What happens when an abandoned inline thread finishes after timeout or cancellation? | Only the result reported by `wait` is persisted. A late thread result cannot replace it. Cancellation reports `interrupted`; the thread itself remains best effort. | T3.3 |
| How does inline execution avoid a second call for one submitted job id? | Keep one handle per id and reject a second submission with different data. Use an existing saved result without rerunning the worker. | T3.3 |
| How are relative executor store URLs resolved? | Resolve them under `RunInfo.project_root`, then open that run's directory. | T3.3 |
| Kinds need to build jobs and journal line starts through the runtime, but the `Runtime` protocol had no way to do so. | Add `definition`, `begin_line` and `build_job` to the `Runtime` protocol. Kinds stay free of engine imports. | T3.4 |
| How does a kind store new frame-local data? | Give `FrameView` a `ctx` setter. The runtime replaces the mapping; kinds never mutate it in place. | T3.4 |
| Can step timeouts be fractional? | Yes. `StepJob.timeout_s` is a float, so short test timeouts work. | T3.4 |
| Where do file parameters resolve? | A literal path resolves under the project root. A reference to an earlier output resolves under the run directory. | T3.4 |
| What does a built job carry besides parameters? | Driver state, run-root file paths, the run view for watchers, and options for executor, log folder, output limit and step source. | T3.4 |
| What advances a frame's position? | `Frame.next_line` returns the current line without moving. Applying the `Next` action moves the position, so a resumed frame points at the line that has not finished. | T3.5 |
| When is `run.started` journaled for a feature with a `When` line? | The journal record comes first, with the plan hash, so a skipped run still has a journal. The `run.started` event for watchers follows only when the `When` step matched. | T3.5 |
| `JournalError` is an exception from inside a kind; does `guarded` turn it into a failed line? | No. `guarded` re-raises it. `Skein.run` catches it with every other engine exception: status `failed`, exit status 4, traceback in `skein.log`, `run.json` written when possible. | T3.5 |
| What does the `executor` argument of `Skein.run` accept? | An executor object or a type name. It replaces every configured executor for that run. `driver_objects` without an executor selects the inline executor. | T3.5 |
| Does `run.json` say why a run failed? | Yes. Besides the documented fields it has `id`, `feature` and `failure` (reason, message, code, attempt), and `Run.failure` exposes the same. | T3.5 |
| Where does `run_feature` put its runs folder, and how does `Skein.run` use it? | `Skein` takes an optional `runs` folder that replaces the `[store]` url. `run_feature` passes a new `tempfile.mkdtemp` folder that it does not delete, so a test can inspect the run afterwards. | T3.6 |
| How do driver objects replace `skein.toml` bindings? | `Skein.run` plans against a copy of the registry in which each object's own contract and a binding for it replace the configured ones. Objects are keyed by binding name; the job's driver entry now carries `binding`, and the worker looks objects up by it. | T3.6 |
| What does `skein_project` give a test? | A function that copies a project folder (without `.runs`, `__pycache__` and `.git`) into the test's temporary folder and returns the copy's path. | T3.6 |
| What arguments does `contract_suite` call each capability with? | Plain sample values made from the parameter annotations (for example `1` for `int`, `["text"]` for `list[str]`). One test per capability checks the return value against the annotation, one level into containers. | T3.6 |
| Where does `Run.explain()` live? | On `Run` in `api.py`. It lists the status, problems, folder, scenario path, failure, and the log of the last attempt of the failing execution. | T3.6 |
| What does a plain `Run` frame use as its id and context? | The caller's frame id and context. Commits in the called frame go to its own copy and are handed back to the caller when the frame ends. | T4.1 |
| What is `i` in the `Each` pass id `<parent>/<i>.<k>`? | The 1-based position of the `Each` line in the plan's lines. | T4.1 |
| How does a failure leave a called frame before stage 5? | A new action, `Unwind(failure)`, pops the frame. The failure becomes the outcome of the caller's `Run` or `Each` line, and `decide` is asked again for that line. `Keep going` records an empty entry and starts the next pass instead. | T4.1 |
| Does `decide` see the outcome of a `Run` or `Each` line when its frame ends? | Yes. `frames.end` and `frames.apply` return the finished caller line with its outcome, and the controller decides on it, so every line passes through `decide`. `apply` and `end` take the runtime to journal and commit. | T4.1 |
| How are the metrics of `Each` passes added without counting them twice? | Each pass's metric growth is summed and committed with the `Each` line. The run totals already counted them when the passes' steps committed, so that commit does not add them again. | T4.1 |
| Kinds sit below the engine, so how does a scenario line ask for a jump, call or return? | A kind returns a `FrameRequest` (in `model/result.py`) as the outcome's action. `decide` turns it into a frame action. | T4.2 |
| Which plan problem covers a route on an unknown code or output? | New code `P026`: a route names a code that is not 0 or declared, an output the step does not declare, an operator that does not fit the output's type, or stands under a line that is not a step. | T4.2 |
| Where does route matching live? | `sdk/routes.py`, shared by the planner check and `decide`. A named code matches through the step's `codes`; `is` and `is not` convert the literal to the output's type; a literal that cannot be converted never matches. | T4.2 |
| The data-flow check did not know that a named `Run` line commits `value`. | A `Run` line with a reference name produces `value` (type unchecked) on every path when every exit of its scenario is a `Return` line, and on some paths when only some are. | T4.3 |
| Where does a `Return` line's value go in the entry scenario? | Nowhere: the run ends, and the root frame's value is not committed. | T4.3 |
| How does the message of a failed `Each` pass name the item? | `pass <k>, item index <k-1>: <message of the pass>`, with the reason of the pass. | T4.4 |
| Are the metrics of a failed pass added to the totals? | No. Nothing is committed for a failed line, so its metrics are not in the context either. | T4.4 |
| How is a loop counter keyed, given that journal records are JSON? | `"<frame id>@<line>:<column>"` of the route. The whole counter map goes into every `jump` record. | T4.5 |
| A `file` parameter filled from `{config.x}` or `{input.x}` arrived as plain text, so the step got a `str`. | Any text value for a `file` or `files` parameter is a path under the project root. A `File` output of an earlier step keeps its run-root path. This refines the T3.4 row on file parameters. | T4.6 |
| Row 2 needs the route feature before the start kind (T7.1) and the wait kind exist. | `tests/features/projects/route-new-mr-then.feature` is the sample feature without its `When` line and with a `Then` step in place of `Wait`. T7.5 switches row 2 back to the real feature. | T4.6 |
| How do feature tests make fake sequences span several jobs? | They pass driver objects to `run_feature`. A fake built from `skein.toml` is created anew for each job, so its `$sequence` starts again every time. | T4.6 |
| What does a `Retry` subline change? | It sets the attempts and a fixed delay (backoff 1, max delay equal to the delay). Which reasons are retried still comes from the step's policy. | T5.1 |
| The caller needs the job of the last attempt (for its attempt number and log folder). | `run_with_retries` returns the result and the last job together. | T5.1 |
| Retries sleep for real, which makes tests slow. | Tests use an autouse fixture in `tests/conftest.py` that replaces `EngineRuntime.sleep` and records the delays. | T5.1 |
| Safe steps are now retried on errors, which changed the call counts in rows 9, 10 and 43. | Those tests now raise on every attempt of a safe step (three times) and count calls with retries included. Row 43 checks that the not-safe step never ran. | T5.1 |
| How does a kind journal `hook.finished`, and with what? | `EngineRuntime.run_job` writes `hook.finished` (job id, phase, `ok`, result) in place of `attempt.finished` for `on_failure` and `cleanup` jobs. `ok` means code 0. `attempt.started` is still written before the hook job is submitted. | T5.2 |
| How do kinds write to `skein.log`? | `log(message)` is now part of the `Runtime` protocol. | T5.2 |
| Are a hook's metrics added to the run totals? | No. A hook cannot change the line's result, and its metrics are not committed. | T5.2 |
| How does `Run.executions` show hook jobs? | In a separate `hooks` list of each execution, so `attempts` keeps only run attempts. | T5.2 |
| What is `{run.failure.step}` when a failure moves outward through `Run` or `Each` lines? | The line that failed first. `Failure` has a `step` field (the line's reference name, or its text when it has none); `decide.py` fills it once and keeps it. | T5.3 |
| In what order does the chart check a failure inside a called frame? | Local `On fail go to:` on the failing line, then the frame is abandoned and the caller's `Run` or `Each` line is checked (outward), then "inside the global handler", then the Background handler. This follows the chart's first question ("under this line, or under a Run or Each line that called it"). | T5.3 |
| Which failure does the run report when the global handler itself fails? | The failure that started the handler. The handler's failure is written to `skein.log`. | T5.3 |
| How is a local handler's `ctx.failure` kept for resume? | The `jump` record carries the failure, and `apply` sets it on the frame's context. | T5.3 |
| Row 51 needs a driver that raises `DriverError(retryable=False)`, but a fake's `$raise` is always retryable. | The test subclasses the fake and overrides one capability to raise the error. The fake script format is unchanged (docs/08 lists only `$raise: "message"`). | T5.4 |
| Which plan problem covers a secret with a default in `[env]`? | New code `P027`. The check uses the name the step or driver reads, after a binding's `env` map. | T6.1 |
| Where is a relative `--env` path resolved, and what if the file is missing? | Against the current directory, like other command-line paths. A missing file is an error, not an empty file. | T6.1 |
| What is the "URL-encoded form" of a secret? | `urllib.parse.quote(value, safe="")`. The masker also masks dictionary keys. | T6.1 |
| How does the worker find `job.json` from a job id alone? | It looks under `steps/<execution>-*/` for the phase folder (`attempt-N`, `on_failure`, `cleanup`) whose `job.json` has that job id. | T6.2 |
| How does the local executor get variable values from the resolved environment? | Every executor has an `environment` mapping (the process environment by default). `Skein.run` sets it to the resolved environment (shell, `--env` file, `[env]`). | T6.2 |
| How is the locator journaled? | As a second `attempt.started` record with the process id in `locator` (the runtime already wrote this since T3.4). `find` reads the last such record. | T6.2 |
| How does the worker log share `step.log` with captured stdout? | Both append to the file, so lines interleave and neither overwrites the other. The worker also logs a warning when it masked an output. | T6.2 |
| What if `skein.toml` configures an executor of type `inline`? | A project problem (`R005`): the inline executor is for tests and cannot be configured. | T6.2 |
| When does the console show a job's step log? | When the job ends: the runtime prints the lines of `step.log`, each prefixed with the reference name. Live streaming while a job runs is left for later. | T6.3 |
| How does the API turn the console on? | `Skein.run(..., console=Console())`. Without a console the API prints nothing. The summary is printed by `Skein.run` at the end of the run. | T6.3 |
| The inline executor wrote secret values into `step.log`. | It masks with the secret values of the job, like the worker entry point does. | T6.3 |
| How does a fake `$sequence` continue across jobs when the fake is built anew for each job? | The fake keeps its position in the driver store (key `$sequence:<name>`), so the sequence continues across jobs and runs. This replaces the T4.6 row on sequences that start again. | T6.4 |
| How does `skein run --driver` pick a driver? | `--driver name=use` replaces the `use` of that driver in `skein.toml` for this run. An unknown driver name is an error. | T6.4 |
| What happens on Ctrl-C during `skein run`? | The runtime cancels the active job, journals `attempt.finished` as cancelled, and stops with exit status 1 and reason `interrupted`. It writes no `run.finished`, so the run can be resumed. | T6.4 |
| What types do `--input` values have? | `--input k=v` gives text. `--input k=@file` gives the content of the file as text. | T6.4 |
| What does `skein run` do with a folder? | It needs `--all`, or it exits with status 2. With `--all` it runs every feature and exits with the highest exit status. | T6.4 |
| Captured stdout of a step reached `step.log` without masking. | When the job has secrets, the worker sends its own stdout and stderr (and those of its child processes) through the masker, line by line, before they reach `step.log`. Output still in the pipe when a worker crashes can be lost. | T6.5 |
| How does the engine learn that an output needed masking, for the summary warning? | The worker writes a fixed warning line to `step.log`. After a job with secrets, the runtime looks for that line and adds `<reference>: <warning>` to the warnings of the summary. | T6.5 |
| Where does row 42 find "the context"? | In the context snapshots under `context/`. `run.json` does not hold outputs. | T6.5 |
| Where does the reason of a skipped run go? | `run.json` gets a `reason` field, the summary a `skipped:` line, and `Run.reason` holds it. | T7.1 |
| Is the `When` job retried? | No. The start kind runs one `run` job, as docs/06 says. Any code other than 0 fails the run with the job's reason. | T7.1 |
| How does a kind give the bus the line and the frame of an event? | `rt.emit` takes two extra keywords, `line` (the bound line, for `only`) and `at` (the frame whose context the watcher sees). The bus removes them; the rest of the data is the event payload, sent to the watcher as its `event` parameter with the event name in `name`. | T7.2 |
| How are watcher jobs numbered, given that job ids hold an execution number? | Each watcher job takes the next execution number, like a line, but writes no `line.started`. `Run.executions` lists lines only, so it skips them. A line's own jobs keep the line's number. | T7.2 |
| Where is the frozen run view of a watcher? | `steps/<NNNN>-<watcher>/run_view.json`: the frame's context with `metrics` set to the run totals at that moment. | T7.2 |
| Does a vetoed line write `line.started`? | No. The gates run before the line starts; a vetoed step never ran, so it has no execution, no hooks and no `step.failed` or `step.after` event. | T7.2 |
| When is `run.finished` emitted to watchers? | After the last frame ends, before the engine waits for async watchers. A skipped or paused run emits none. | T7.2 |
| Which watchers does `only` filter? | Events that belong to a line (`step.*`). Events of the run (`run.*`, `scenario.started`) reach every watcher that lists them. | T7.2 |
| How does the wait kind read the clock and keep its state? | The `Runtime` protocol gets `now()`, `wait_checked(state)` and `resumed_wait()`. `WaitState` (deadline, checks, failures in a row, next check) is a frozen model class; `wait.checked` journals it with the line's execution number after `begin` and after every check. | T7.3 |
| Where do `begin` and `check` jobs of a wait line keep their files? | `steps/<NNNN>-<ref>/begin-<n>/` and `check-<n>/`. The `check` number counts every poll, so `ctx.attempt` of a check is its poll number. Both use `check_timeout` as their job timeout. | T7.3 |
| Which `check` results count as a failed check that the next poll retries? | A job that ends with reason `error`, `timeout` or `crashed`. A `Result` the step returns, code 1 included, finishes the line like a task. A pending check resets the count. | T7.3 |
| What happens when `begin` fails after its attempts? | The line fails with that reason, after its `on_failure` and `cleanup` hooks. No check runs. | T7.3 |
| When does the last check before the deadline run? | The next check is at the earlier of now plus `poll` and the deadline. A check that is still not done at or after the deadline fails the line with reason `timeout`. | T7.3 |
| Model data can hold times. | `to_json` writes a `datetime` as ISO text and `from_json` reads it back. | T7.3 |
| Where does resume find the run inputs? | `run.started` journals the run inputs next to the plan hash. The configuration is read again from `skein.toml`. | T7.4 |
| How does replay tell the counted commits from the summed ones of `Each` passes? | Each `commit` record has `count`: false when the run totals already hold its metrics. | T7.4 |
| How does replay restore the failure of the global handler? | The handler's `jump` record carries the failure and the failing step. | T7.4 |
| Which record ends a paused run? | `run.paused`, written by the controller after async watchers finished, with what the run waits for. A paused run has no `run.finished`. `run.json` has a `waiting` field: line, step, text, deadline, next check. | T7.4 |
| In which mode does `skein resume` wait? | Exit mode, so each resume makes one check, unless `--wait block` is given. `[skein] wait` applies to `skein run` only. | T7.4 |
| Do watcher jobs add to the metric totals? | No. A watcher's result, metrics included, goes to the log and the journal only. | T7.4 |
| What does `resume` answer for an unknown, finished or locked run? | Status `invalid`, exit status 2, with a problem that says why. | T7.4 |
| Row 2 used a stand-in feature until stage 7 (T4.6). | Row 2 runs the sample `route-new-mr.feature` again, with its `When` and `Wait` lines. The stand-in `tests/features/projects/route-new-mr-then.feature` is removed. | T7.5 |
| How does replay restore `state.failed` of a finished run? | The `run.finished` record carries the failure (or null). | T8.1 |
| What does a full replay compare against? | The controller writes `context/root.json` at the end of every run that is not paused. | T8.1 |
| Is an async watcher job a pending record? | No. Nothing waits for it again, so replay leaves it out of the open attempts. | T8.1 |
| How does resume continue a line that started but was not decided? | It runs the line again with the same execution number and no new `line.started`. Jobs the journal shows finished give their journaled result without running; the unfinished attempt follows the table of docs/03 §7. Events and retry delays of that part are not sent or waited again, and a commit already journaled is not written again. | T8.2 |
| How does resume finish a line whose called frame returned? | The `return` record is enough: the engine decides the caller's line from it (and from the value commit if one followed). A failed `return` record carries its failure for this. | T8.2 |
| What happens to an unfinished watcher job on resume? | It is not resumed. A gate runs again when its line starts again. | T8.2 |
| Where does an attempt run again? | In `<folder>-r<n>` next to the first folder, with the same job id and attempt number. The worker takes the newest folder for the job id. | T8.2 |
| When does resume kill a job process before running it again? | Never in V1: an executor that finds the job alive waits for it (case 2), so a rerun never meets a live process of the same job. | T8.2 |
| Can a run interrupted in its `When` line resume? | Only if the When line committed. Otherwise resume refuses; start a new run. | T8.2 |
| Which result does an interrupted attempt that is not safe get? | Code 1, reason `interrupted`, not retryable, journaled as its `attempt.finished`; hooks then run as for any failure. | T8.2 |
| Which plan problem covers a dry run without `dry_outputs`? | New code `P028`, one per line: a step with outputs that a dry run does not execute (a capability that is not read-only, or any Wait step) and whose `dry_outputs` are missing or do not give every output with its declared type. | T8.3 |
| How is a line a dry run does not execute journaled? | One `attempt.finished` with job id `<run>/<execution>/run/1`, the dry result, `skipped: "dry-run"` and the capability names; there is no `attempt.started` and no hook runs. | T8.3 |
| Are watchers executed in a dry run? | Only those whose capabilities are all read-only. Any other watcher job is not started. | T8.3 |
| Does a resumed dry run stay dry? | Yes: resume reads `dry_run` from `run.json`. | T8.3 |
| In which order does the catalog list steps? | By keyword (When, Then, Wait, Watch), then by name. A step without examples shows its keyword and pattern as its example line. | T8.4 |
| Where does `skein step` keep its one-line feature? | In `<runs>/.steps/step-<hash of the line>.feature`, so the run can be inspected and resumed like any other. `describe` plans its line in a temporary folder. | T8.4 |
| Which plan problem covers `skein step` reading other references? | New code `P029`, one per reference outside `input` and `config`. | T8.4 |
| How does `describe` show a binding? | A reference as written (`{config.team.channel}`), a literal as `the value <json>`, a template as `the text "<text>"`. | T8.4 |
| How does resume find a run whose engine was killed? | The controller writes `run.json` with status `running` (no exit status) right after `run.started`; the final write replaces it. `skein runs --status running` lists such runs. | T8.5 |
| How do rows 27 and 28 simulate the crash? | The test kills the engine and then the worker's process group, as a machine crash would. Killing only the engine leaves the worker running, and resume then waits for it (case 2). | T8.5 |
| What happens where the code does less than the docs describe and no test covers it? | The docs stay as the specification. The gaps are listed in tasks/reports/T9.2.md for review before phase 2. | T9.2 |
| How are secrets masked in structured data? | Values, not text: outputs, metric names, the result message and driver-store values are masked string by string. Masker forms: value, standard/URL-safe/unpadded base64, URL-encoded, JSON-escaped, and each line of 8+ characters of a multi-line secret. Driver-store JSON is written with `ensure_ascii=False`. Secrets under 4 characters stay unmasked; file outputs are not masked. The test `test_masking_callback` no longer expects the number `42` inside an output to be masked, because only strings are masked. | T10.2 |
| What did T10.1 change besides the lock test? | `make check` also runs `mypy tests` (not strict; `skein_sample` imports are untyped by design). `ps` is called with `-ww` so a long command line is not cut at 80 columns (it made `test_find_a_live_and_a_dead_job` fail). | T10.1 |
| Who decides that a run is locked? | `flock` only. If it succeeds the lock is taken over whatever the file holds; the pid in the file is never checked for liveness. Refusals say `run is locked by process <pid>` when the file has a valid pid, else `run is locked by another engine`. | T10.3 |
| In which order does `Skein.resume` work, and what if the journal is unusable? | Lock first, then read `run.json` and the journal. A journal that is missing, empty, unreadable or does not start with `run.started` gives status `invalid`, exit 2, problem `R006` naming the file. | T10.3 |
| How are unknown scenario names checked? | `check_targets` (planner) reports `K004` for routes, a line's `On fail go to:` and the Background handler, with a "did you mean" hint; the scenario kind keeps reporting `Go to`, `Run` and `Each`. A line's `On fail` is located at its step line, the Background one at the `Background:` line, because the model does not store the sub-line's location. `graph.py` still builds no edge for an unknown target; the check reports it. | T10.4 |
| Is `With` checked against the binding's contract? | It already was: a missing binding is `P015`, a contract without a declared capability is `P016`. Tests added; the bug did not reproduce. | T10.4 |
| Which sub-lines may stand under which keyword? | The table `SUBLINE_UNDER` in `language/parser.py`, equal to the "Under" column of the docs/04 sub-lines table (a test compares them). A sub-line elsewhere is `S034` and is dropped, except a route, which is kept so that the planner also reports `P026`. | T10.4 |
| What is a "frame" for loop-cap counters? | An activation: each pushed frame, a plain `Run` included, gets an id (`call-N`, journaled with the `call` record; `root` and `Each` pass ids otherwise). Resume rebuilds it from the journal. | T10.5 |
| When is a used-up route decided? | Before the line commits: the task and wait kinds ask the runtime (`cap_failure`); the line fails with `loop_cap` and no `commit` record is written for it. | T10.5 |
| Which edges does `check_loops` follow? | Next, jump, route, local handler and global-handler edges, but not capped routes (a cycle through one is bounded). A forward route is no longer reported when the only way back is capped (reproduced, fixed). | T10.5 |
| How does the lexer treat a `"""` line with bad indentation? | The indentation problem is reported (`S001`/`S002`) and the line still opens a doc string, at the next level up (a tab counts as two spaces), so its body and closing fence are consumed. | T10.6 |
| New syntax problems | `S035` a second doc string under one line, `S036` a second Background `On fail go to:`, `S037` a second `With` for one driver under one line. The first value is kept. | T10.6 |
| Tags above a `Watch` line in Background | Allowed (docs/16): the tags belong to that line. Tags above `On fail go to:` or at the end of Background are still `S040`. | T10.6 |
| What keyword does `And`/`But` take after a line that did not parse? | The keyword of that line if it had one (so `And` after a broken `Run` is a `Run` line and is reported as such); otherwise the keyword above stays in force. | T10.6 |
| What happens when a watcher's job cannot be built or submitted? | `Bus.emit` catches the error per watcher, logs it to `skein.log` and journals a new record `watcher.failed`. An async watcher is skipped; a gate is treated as no answer and vetoes the line. Journal errors still propagate. | T10.7 |
| How are `config`, `input` and nested references checked at plan time? | `D008` a `{config.…}` path missing from the loaded `[config]` (not with `?`); `D009` a config value or given input value that cannot become the parameter type (same conversion rules as the engine: numbers from numeric text, a path as text, lists); `D010` a path deeper than `{ref.output}` into an output that is not a `dict` (or a `Run` value). A reference in a template has no parameter and is not type-checked. | T10.8 |
| When does a `Wait` deadline start, and how does resume know whether `begin` ran? | The deadline starts with the line and is journaled in a `wait.checked` record with `begun: false` before `begin` runs; a second record with `begun: true` follows `begin`. A resumed wait with `begun: false` runs `begin` again under the same deadline. | T10.9 |
| What does the record of a check that completes mean on resume? | Every check, the last included, writes `wait.checked`. A state with checks > 0, no `next_check` and no failures is the record of a completed check whose commit may be missing: resume runs that check again (its job result is replayed). | T10.9 |
| A check failure that is not retryable | Fails the line at once with its reason (was: retried at the next poll). The existing `WaitState` gets the field `begun` (default true, so old journals read as before). | T10.9 |
| What does `Return` of a null value commit? | `{value: null}` under the line's reference name; a scenario with no `Return` still commits nothing. The `return` journal record carries `returned`, so resume does the same. | T10.10 |
| Where do installed driver contracts show up? | `Registry.installed` reads the `skein.drivers` entry points (each names a `Driver` class; a broken one is project problem `R007`). `skein list drivers` lists the bound drivers (`source: skein.toml`) and the installed contracts (`source: installed`). Installing a package binds nothing. | T10.10 |
| In which order are `run.finished` and `run.json` written? | Journal first. `run.finished` now carries metrics, path and skip reason; a `run.json` still saying `running` under a finished journal is completed by `skein resume`, which then reports the run's final status. Paused runs keep the old order (run.json, then `run.paused`). | T10.10 |
| How does the local executor find a worker whose pid was not journaled? | `attempt.started` with the job id is already journaled before the submit. `find()` now also scans the process table for a live worker whose command line has `skein.worker <job id>` and this run's `--store`. | T10.10 |
| Which environment does a step see under the inline executor? | The resolved environment (shell, env file) that also builds the masker: `execute(..., environment=...)`; without it (the worker process) `os.environ`. | T10.10 |
| How do tests check the order "the handler's scenario.started" in the journal? | `scenario.started` is an event, not a journal record. The journal record of entering the handler is `jump` with `handler: true`; rows 14 and 54 assert the order up to it. | T10.11 |
| Which docs examples are planned against which project? | Every `gherkin` block of the docs and the README is planned against `examples/skein_sample`, except the README quickstart `greet` line, which is planned against `examples/quickstart` (it uses that project's step). | T10.11 |
| What do the `S0xx` syntax problem codes mean? | `S001` tab in indentation; `S002` odd indentation; `S003` doc string not closed; `S004` a tag line with a word that is not a tag; `S010` reference not closed; `S011` empty reference; `S012` bad reference name; `S020` a control line (`Go to`, `Run`, `Each`, `Return`, `Fail with`) not well formed; `S030` an unknown sub-line; `S031` a sub-line given twice; `S032` not a duration; `S033` `Keep going` outside `Each`; `S034` a sub-line under a keyword that does not allow it; `S035` a second doc string; `S036` a second Background `On fail`; `S037` a second `With` for one driver; `S040` tags that belong to nothing; `S050` a line indented deeper than allowed, or a line under a sub-line; `S060` `And`/`But` with no line above; `S061` `Return` not last; `S062` two scenarios with one name; `S063` no `Feature:` line (or an empty file); `S064` two Backgrounds; `S065` Background after a Scenario; `S066` a line without a keyword; `S067` something outside the Feature; `S068` a Feature or Scenario with no name. | T10.12 |
| What do the plan problem codes `D008`, `D009`, `D010`, `K004`, `R006` and `R007` mean? | `D008` unknown `[config]` key; `D009` a config or input value of the wrong type; `D010` a path into an output that has no keys; `K004` an unknown scenario in a jump, call, route or handler; `R006` a run that cannot resume because its journal or `run.json` is unusable; `R007` a broken `skein.drivers` entry point. | T10.12 |
| What happened to `tasks/HANDOVER.md`? | Deleted: it described the state at the end of Stage 6. `AGENTS.md` now says where the project stands and how to continue. | T10.12 |
| `Rows`, `Slice` and `Chunk` would push `sdk/step.py` past 300 lines. | They live in `sdk/values.py` next to it, are exported from `skein.sdk` modules and from `skein`. | T11.1 |
| How are `Rows` and `Chunk` paths kept in the context and in a job, which hold no absolute paths? | `source` stays a string and a `root` key (`run` or `project`) is added beside it; a URI (`://`) has no `root`. `Rows.index` is stored as a `File` (`{"$file": …, "root": "run"}`). The worker turns them into local paths for the step, and a returned `Rows` back into relative ones. A source outside both roots, or an index outside the run store, is an output error. `to_json` and `from_json` of the classes use plain strings. | T11.1 |
| Which sources does `job.inputs` list? | Like `File`: the paths in the run store (`root` is `run`): the index of a `Rows`, its source when that is a snapshot or an earlier output, the same for a `Slice` through its `rows`, and a `Chunk` source in the run store. A project path is not in the run store (the project is mounted) and a URI is read by the worker itself. | T11.1 |
| Which fields of a value can a reference read? | `{ref.rows.<field>}` for every field of `Rows` (D010 otherwise). A `rows`, `slice` or `chunk` parameter takes no literal and no text from `input` or `config` (D009). | T11.1 |
| `make check` already failed on `main`: the docs/19 examples use the sub-lines of T11.2. | Those four tests (`test_docs_examples.py`, `19-large-sources.md-1/2`) stay failing, unchanged, until T11.2 builds the sub-lines. Every other check passes in T11.1. | T11.1 |
| Stage 11 asks for new codes `S035` and `S036`, but T10.6 gave those numbers to a second doc string and a second Background `On fail`. | The new problems are `S038` (a batch or chunk sub-line that does not fit the source, or a malformed size) and `S039` (a `Rows` or file source without its sub-line). docs/19 and `tasks/11-v0.1.2.md` use the new numbers. | T11.2 |
| Where are `In batches of` and `In chunks of` kept? | As `SubLines.batch` (rows) and `SubLines.chunk` (bytes). The plan hash leaves them out while they are unset, so a plan that does not use them keeps its 0.1.1 hash and a paused 0.1.1 run still resumes without `--force`. The golden models in `tests/unit/language/fixtures` gained the two fields (`null`). | T11.2 |
| Which sources does the planner type? | Only step outputs (`list…`, `Rows`, `File`) and `Each` results, which have a type. An input or config value, a `Run` value or a loop variable is a value: the scenario kind checks it when the line starts and fails the line with `error` (a text value is a project path, so a file source, as for `file` parameters). A wrong output type is still `D004` from the data-flow check ("the Each list takes list"). | T11.2 |
| Where is the `slice`/`chunk` rule checked? | In the new `planner/each.py` (data flow is past 500 lines), for `{each.x}` references: D004 when every `Each` with that variable has a known source of the other kind. Other references are already D004 or D009. At run time a parameter of these types that holds another value fails the line with `error`. | T11.2 |
| The second gherkin example of docs/19 could not parse or plan: no `Feature:` line, `{inputs.video}`, and no `Hash piece` scenario. | Completed it (`Feature: Checksum a video`, `{input.video}`, a `Hash piece` scenario with `Then hash the chunk {each.piece}`). The docs/19 examples are planned against the sample with the stand-in steps of `tests/support/rows.py`, like the README quickstart line is planned against the quickstart project. | T11.2 |
| The scenario kind builds the `EachSource`, but kinds (layer 4) cannot import `engine/each.py` (layer 6). | The `EachSource` protocol is in `model/protocols.py` with the other protocols; `ListSource`, `RowsSource` and `BytesSource` are in `engine/each.py`. The kind asks for its source through a new `Runtime.each_source(line, frame, value)`, which also does the `stat` (and the `clone` of T11.4). `from_record(record, value)` is a function of `engine/each.py` that picks the class, not a method of the protocol. | T11.3 |
| In which form do sources hold and pass values? | The JSON form the context and jobs use: a slice is `{"$type": "Slice", "rows": <the Rows value>, "start", "stop"}`, a chunk `{"$type": "Chunk", "source", "root", "start", "stop", "size", "mtime_ns", "snapshot"}`. The worker makes the objects. | T11.3 |
| What does the first `call` record of a bytes line carry besides `source`, `count`, `chunk`, `size`, `mtime_ns` and `snapshot`? | `path` and `root` of the file the chunks read (the snapshot when there is one), so resume rebuilds the chunks without reading the configuration or the file. A `call` record without `source` (written by 0.1.1) rebuilds a list. | T11.3 |
| `CallEach` and `FrameRequest` carried `items`. | Both carry `source`. `CallEach` still accepts a plain tuple or list, which becomes a `ListSource`, so code and tests that build a list fan-out directly work as before. | T11.3 |
| docs/19 gives the store method as `clone(path) -> str | None`, but the snapshot must be in the `Each` line's step folder, which the store does not know. | `clone(path, to) -> str | None`: `path` is the local file, `to` the run-store path (`steps/<NNNN>-<ref>/snapshot/<name>`); docs/19 updated. The engine passes the folder through `Runtime.each_source`. On any `OSError`, an unsupported platform or file system, the partial target is removed and the result is `None`. | T11.4 |
| Which size and modification time does a cloned source carry? | The size of the snapshot, and the modification time of the original read just before the clone (`snapshot: true`, so nothing checks it later). | T11.4 |
| How is the clone tested where the machine has no copy-on-write file system (this one: ext4)? | The fallback and the `FICLONE` call are tested everywhere with the clone made to fail; the engine path with a snapshot is tested everywhere with a test-only stand-in that copies; the real clone tests skip with "no copy-on-write file system here" and run on macOS APFS. | T11.4 |
| With `--force`, which batch or chunk size does a line that had started use after its sub-line changed? | The recorded one: resume rebuilds the source from the line's first `call` record and the context value only, never from the current plan or file. The new size applies the next time the line starts. | T11.5 |
| How is the size of `results` measured, and when? | As `json.dumps(results, ensure_ascii=False)` in UTF-8 bytes, the way step outputs are measured, before each next pass and before the line's commit (in `frames.next_pass`, which resume also goes through). Each result is measured once and the brackets and separators are added, so the check does not grow with the number of passes. Over the cap the line fails with `error` at once; it is not a failed pass, so `Keep going` does not apply. No existing test relied on unbounded `results`. | T11.6 |
| T11.7 says "tag `v0.1.2` and push it"; who tags? | The maintainer, after the pull request is merged into `main`. The branch ends with the version set to 0.1.2 and no tag; `git tag --list v0.1.2` is empty. | T11.7 |
| Which tests are rows 60 to 63 of the matrix? | Existing Stage 11 tests, renamed `test_row_NN_…`: 60 the slice passes and the memory test, 61 the chunk passes, 62 the clone and no-clone tests (the read-time check of size and modification time belongs to the `files` driver), 63 the cap at pass 4. | T11.7 |
| A clone already at the target (the engine stopped after cloning and before the journal recorded it, so the line starts again) | `clone` returns the existing snapshot instead of failing; it never deletes a file it did not create. | review of T11.4 |
