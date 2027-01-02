# Changelog

The first public tag of this repository is `0.11.0`.

## Unreleased

### Added

- `self.trace` gives a driver the trace and the span of its running call, with the value of the header `traceparent`, so that a service which keeps traces of its own can join them ([docs/08](docs/08-drivers.md#the-trace-of-a-call)).
- `skein uses [project]` and `Skein.uses()` list what the flows of a project use, as one JSON document: drivers, secrets, hosts, settings and contracts. What a flow builds while it runs is listed as unknown, with its place; `--strict` makes that an error. The document has a JSON schema in `src/skein/planner/uses.schema.json` ([docs/11](docs/11-config-cli-api.md#what-a-project-uses))
- A driver may say which parameters of its capabilities name a host (`host_parameters`) and which values are listed under its contract (`contract_values`) ([docs/08](docs/08-drivers.md#what-a-project-uses))

## 0.11.3 (28 December 2026)

### Added

- A tracer may have a method `problems(settings)`. `skein check` reports what it says as problems at `[tracing]`, and `skein run` warns before the first step ([docs/18](docs/18-interface-and-packages.md#tracer-packages)).
- Drivers have `self.excerpt(text, limit=300)`: it masks secrets, then shortens the text, for an error or a log line ([docs/08](docs/08-drivers.md#text-of-a-service-in-a-message)).

### Fixed

- A worker no longer drops the end of a step's output when copying it is slow. It drops output only when copying stands still for 3 s, and says so in `step.log` ([docs/15](docs/15-failure-modes.md)).
- `skein check` and `skein plan` warn about a secret of the tracer that has no value, as about every other secret. It is no problem there any more.
- On Python 3.11, an option can stand between two arguments, as on 3.12 and 3.13: `skein show last --json 4` works. On every version, an option can stand inside a list: `skein lint a --json b` works.
- A new run no longer takes the run id of another run, in `.runs` or in the remote store. A second run with the same id took the results of the first, so a step could be left out, for example the step under `OTHERWISE`, or wrote over its `run.json`. `Result.explain()` now names a step under `OTHERWISE` that failed, and why.

### Security

- A secret is masked as `repr` writes it, as text and as bytes, and as `ascii` does, also in JSON. A secret of up to 10,000 characters is also masked as `repr` of `repr` and as `repr` of its JSON.
- A secret that is not valid UTF-8 is masked, and a job with such a secret starts.
- `Driver.excerpt` masks a secret with a tab or a line end that a control character cuts. Outside a job it builds its masker once for each set of secrets.
- The record of a driver call and the log of a step are written also when they hold half a surrogate pair.
- Control characters in the text of a service no longer reach the terminal. `Driver.excerpt` gives one line without them, and masks a secret that they cut in two. The commands show them in a visible form, such as `\x1b`, or as a space. What a step prints and the files of a run keep them ([docs/10](docs/10-security.md#control-characters)).
- `--json` also escapes DEL, C1, U+2028, U+2029, the signs that turn the direction of writing and half a surrogate pair.
- Half a surrogate pair in the message of an error no longer ends the job without an answer.
- `Skein.triggers()` masks secrets in the errors and problems of a trigger writer.
- Secrets are masked in the problem of a driver, a service or a step that raises while it is imported: those of the project that are known, and the variables of its bindings.
- What a store plugin raises besides `StoreError` is a `StoreError` now, with a masked text that has its type and place, and a command ends without a traceback: `run` and `rerun` with exit status 4, `resume` with 4, or with 2 when it cannot read the run from the store. For a run that is on this machine, `show` and `export` put the masked traceback in its `skein.log`.
- A worker does the same: with `--access sync` it ends as for a store that cannot be reached.
- `skein show` says on the error stream when the run store did not answer and it shows what this computer has.
- `skein once done` and `skein once forget` that stop halfway say which records they changed.
- `skein catalog --format json` escapes control characters, as `--json` does.
- The probe of a driver and the errors of the run store mask the secret variables that the driver contract declares.
- `skein once` and the `Skein` methods for the records of `ONCE` give a short, masked error when the run store refuses a request.
- The engine on another instance masks the secret variables of the store's driver contract in the errors of the run store.
- A secret is masked in JSON that is nested in JSON, up to four deep, with `ensure_ascii` on or off.
- Each line of 8 or more characters of a secret with several lines is masked in the same JSON forms.
- Places of secrets that overlap, with each other or themselves, are masked whole. A mask does not leave half an escape of JSON behind.
- Masking with a secret of thousands of lines, or of backslashes only, is much faster.

## 0.11.2 (27 December 2026)

No change of the program.

- The first sentence of the README says what Skein is.
- A version has a release on GitHub, made after the files are on PyPI: the wheel, the source archive and `SHA256SUMS`, with GitHub's proof of where they were built. To check a file: `gh attestation verify <file> --repo iRavenIO/Skein`.

## 0.11.1 (27 December 2026)

The first version on PyPI. No change of the interface.

### Security

- A secret with letters outside ASCII together with a quotation mark or a backslash was not masked in JSON. It is masked now.
- The message of a run that ends because the store or the files of the job fail (exit status 4) is masked.

### Changed

- The install line of a page of `skein docs` is `uv add <name>`. A package with a classifier `Private ::` keeps its git address.
- Text files are read and written as UTF-8, whatever the locale. An env file may begin with a byte order mark.
- When the engine itself fails, the run and the console give a short reason and the place of the log. The exit status stays 4.
- `run_flow` and `plan_flow` with a relative path take the project above the flow. A `root` that is given still wins.
- `skein runs summary` accepts the end of a run id, as `show` and `export` do.
- `skein migrate with` and `skein migrate requires` read `.feature` files too.
- `skein export` of a run whose files were in a `memory://` store says so, and what to set.
- The pytest plugin registers the mark `own_executor`.

### Fixed

- `skein rerun`: a broken `run.json` gives an error and no traceback; `--from` works after an engine that was killed as the branch of the line began; the lock of the new run is released when the copy of the start fails.
- `skein rerun --from` works when only the line before it uses a driver. It ended with `the settings of drivers.<name> were not resolved`.
- A worker ends when nobody reads its output any more.
- A very long duration, or a backoff that grows beyond every number, no longer stops the engine.
- `skein lint` and `skein docs` work for a package that prints when it is imported. `skein lint` accepts `skein-core[extra]`, and one broken fixture no longer hides the other problems.
- A file that is not text as an `--input` file, a `skein.toml` that is not UTF-8, and write errors in `export` and `docs` give an error and no traceback.
- `skein migrate flow` also changes `flows` in `skein.toml` when it renames the folder.
- The local executor closes its log file when a worker cannot start. The inline executor also reads a log with bytes that are not UTF-8.
- A worker no longer writes the late output of a child process to a closed file, and two threads that log at the same time no longer get the same `record_id`.
- `ctx.log` fills `%(name)s` from a single mapping. `contains true` finds the word `true`. A rule such as `in:1,2|int` gives an `int`.
- `contract_suite` accepts `Literal` types.

## 0.11.0 (25 December 2026)

A run in parts: one flow in several jobs of a CI. Additions to interface 1: every package for 0.9 works as it is.

### Added

- `skein show` of a failed line says where its log file is, as a path that can be copied. In JSON it is the field `log`; with a remote store and a file that is not here, `log_in_store` is its address, and `log_maybe_in_store` when the store did not answer. `show` then shows what is here.
- `skein part start`, `next` and `end`: a run that goes on from job to job. Each writes one line of JSON last, and fills `GITHUB_OUTPUT` or a dotenv file.
- `skein part list` and `Skein.parts(flow)`: the parts of a flow, with the tags and secrets that each job needs, and why a flow must be one job.
- `[ci] together` in `skein.toml` joins neighbouring lines into one job, by their keys.
- `skein.testing.parts_conformance`: proves that a flow run in parts is the same run as a whole one.

### Changed

- The package is called `skein-core`. The name `skein` on PyPI belongs to another project. The command, the import and the entry points stay `skein`. A project that has `skein` in its dependencies replaces it with `skein-core`; a package depends on `skein-core>=0.9,<2`, and `L004` asks for it.
- `skein part next` on a run that is over and failed still does nothing, and now ends with the status of the run, not with 0. A repeated job in CI turned green.
- `skein part start`, `next` and `end` write their line of JSON when the output is no terminal, or with `--json`; in a terminal the result stands in words. A command to copy is written as the person started it (`uv run`, `--root`, `--env`), and failures are shorter and name the next command.
- A key of `skein.toml` that nothing reads is a problem (`C002`), in every table. A setting of a driver, such as `endpoint_url`, under `[drivers.<name>]` was ignored without a word; it goes in `config/drivers/<name>.yaml`.

### Fixed

- A step loads the same module as the engine when `PYTHONPATH` has one of the same name as an installed package. Before, the process of a step took the installed one.
- A step runs the code that is in its file. A file that was edited in the same second and kept its size ran its old code, from the `.pyc`, and the cache kept the result under the new code.
- `skein docs`: the install line is one `uv add` command; hand-written notes come first; a driver page over 400 KB is split by group; relative links of docstrings and versions that are no number are left out; a home of several packages is titled by what they hold.
- A run that follows an engine that is a job (`--on` with `--wait`) shows a person only the place in the project and the message of a traceback, as a run in the terminal does.
- A resume is refused (`R003`) when the values or outputs of a step have changed since the run started, at the same path too. A changed body, timeout or description is allowed.
- A stopped run goes on in the same project at another path, such as the checkout of the next job. Before, it was refused as a changed flow (`R003`). A run that 0.10 or older began in a folder store still goes on only at its own path.

## 0.10.0 (24 December 2026)

What is done instead when a line fails, and a new look of the command line. Additions to interface 1: every package for 0.9 works as it is. Two things to do: write the wiki pages of a package again with `skein docs`, and read failures from the error stream.

### Added

- For editors: `skein check --text <flow>` and `skein scope --text` read the text of one flow from the input, and `skein list steps --json` says the file and line of each step.
- `OTHERWISE <the sentence of a step>` under a `GIVEN`, `WHEN`, `THEN` or `WAIT` line: what is done instead when the line has failed for good, in the same run. The outputs of the step take the place of those of the line. The step can read `{failure.step}`, `{failure.reason}` and `{failure.message}`. The plan checks that the step gives every output that is read (`P056`).
- `OTHERWISE` under a `RUN` line and at the end of a scenario: what is done instead when the call, or a line of the scenario, has failed. The order goes from the inside out: the line, its `ON [failed]`, its scenario, the `RUN` line, the handler of the run. A call or a pass that is settled counts as passed; the `RUN` line of such an outline has the output `settled`, their number.
- `OTHERWISE` under a line with `ONCE` settles a lost answer. When the step passes, the record is `done` with its outputs; when it skips the line, `done` without outputs; when it fails, a later run runs only the `OTHERWISE` again. The step has the hash of the key as `ctx.once_key`.
- `OTHERWISE the line is skipped`: a step of the core. The line counts as skipped and the flow goes on.
- `OTHERWISE the line is done again`: a step of the core, only under a line with `ONCE`. After a lost answer the next run does the line again.
- `skein once list --lost` shows the lost answers, and `skein once done` says that a thing was done. In Python: `Skein.done_once`. The state in the list is `done`, `started` or `lost`.
- `skein scope` shows `failure.step`, `failure.reason` and `failure.message` on an `OTHERWISE` line.
- `settled`, the list of the failed lines that their `OTHERWISE` settled: in `run.json`, as `Run.settled`, and in the JSON of `skein run` and `skein show`. `skein run` ends with their count. `skein show`, the call records and the spans name the first failure and the step that ran instead.
- `skein.testing.run_step`: runs one step without a flow, also with a failure that the test makes up.
- `@otherwise` and `Otherwise`: a step for `OTHERWISE`, with the fields of `@then`. `ctx.failure` says why the line above failed; it is `None` in every other step. `Skip("why")` is what such a step returns when nothing has to be done. A package that uses one of them depends on `skein>=0.10.0,<2`.
- In a terminal every command writes for a person: the state first (`ok`, `failed`, `waiting`, `skipped`), columns under each other, and a sentence goes on under itself. `…` stands only where a value of less weight does not fit. `skein run` shows what is done, what goes on now and what waits. Bold marks what matters and dim the rest; only `ok`, `passed`, `waiting`, `paused`, `warning` and `failed` have a colour, a named one of the terminal. One empty line stands between two groups, numbers end at the same place, and a command to copy is never dim or cut. The heading and the result of a run count each line once. The word of a result is bold (`passed   4 lines in 3.5 s`, `failed   2 problems in 1 file`), and the command to run next stands last.
- `--color auto|always|never` on every command. `auto` shows colour in a terminal; `NO_COLOR` switches it off.
- `skein` alone says what to do first. `skein --help` has a sentence for every command, and the help of a command one for every option.
- `skein.look`, for command packages: `out`, `err`, `Screen`, `Cell`, `table`, `failure`, `problem`, `problems` and `say`. It adds to interface 1; a package that uses it depends on `skein>=0.10.0,<2`.

### Changed

- A record of `ONCE` is changed only by the job that wrote it, or when it says `lost`. When another run still works on the same thing, the line fails with `interrupted` and its `OTHERWISE` runs, with `ctx.failure.unknown` false and without a change of the record. `skein once done` with a part of a key leaves such a record; the start of its hash names it all the same.
- Version 0.9 did not mark a lost answer in its record. When the runs are in a folder, such a record counts as lost once its run has passed or failed. In a remote store find it with `skein once list`, then use `skein once done` or `skein once forget` with its hash.
- `skein once done` and `skein once forget` with one part of a key take only records of this project, and say how many of other projects they left. In Python: `Skein.once_of_others`.
- Text of others, such as the error of a server, is shown in a terminal without its control characters.
- A command to copy that is too wide for the terminal is never broken inside quotes: what is copied gives the same words.
- The frames of a Python traceback are one line for a person in a run: the file, the line and the function. The logs and a pipe have all of them.
- `P001` names each step with its file.
- `OTHERWISE` is a keyword and a reserved word. A scenario, an `AS` name, a `PER` variable or an input of `NEEDS` named `otherwise` is `P011`: give it another name.
- A failure has three lines on the error stream: what happened, with the place and the code, then why, then what to do now. The first line holds the sentence of before. A mistake in the arguments no longer lists all options. A failure that `skein` wrote to the output is on the error stream now.
- In a pipe, `skein run` also writes a line when a step ends (`line 5: ok in 0.4 s`). All its lines of before are there. The JSON output and the exit statuses are the same.
- In a terminal, a help has one line of usage and groups with a bold head, and `skein catalog` and `skein describe` have the look of the other commands. A pipe gets the same text and the same Markdown as before.
- The pages of `skein docs`: the example of a step is a `skein` block, the install line says how to install from a clone, and `Home.md` has the whole first sentence of a docstring, not its first line. Write the pages of a package again with `skein docs <folder> --out <wiki>`; until then `--check` says that they changed.
- The README begins with the logo, the smallest flow and its output. Every flow in the documents is a `skein` block, and each example shows the output of a real run.

### Fixed

- `skein once done` while the job of the record finishes no longer costs the job its outputs, and `skein once forget` at that moment no longer leaves a record that names removed files, unless the job hangs for more than ten seconds. The next run then says that the outputs are gone, and names `skein once forget`. A job that fails leaves a record that a person said is done.

### Known not to work

- A job that is killed while it uploads its files leaves a record `started`. Settle it with `skein once done` or `skein once forget`.

## 0.9.2

Three additions to interface 1, for packages with a service and for tools that write trigger files. Every package for 0.9.0 or 0.9.1 works as it is. A package that uses one of them depends on `skein>=0.9.2,<2`.

### Added

- `--driver <service>=fake:FILE` also works for a service whose `contract` is a property. The core takes the contract from the service with its resolved settings; no secret needs a value.
- `setting([], variables=True)` in the `Config` of a service: the variables that its entries name reach the job of the service, and the secret ones are masked, as for a driver binding. Until now such a setting had no effect in a service. As for a binding, a variable that is named and not set stops a run (`P017`).
- `accepted` and `starts` of the answer of `Skein.triggers`: the `START` lines that each asked writer took, and all of them. So a tool can name a flow that the chosen writer does not start.

## 0.9.1

Three additions to interface 1, for packages with a trigger writer or a tracer. Nothing else changes: every package for 0.9.0 works as it is, and a run that waits since 0.9.0 can be resumed. A package that uses one of them depends on `skein>=0.9.1,<2`.

### Added

- `StartLine.secrets`: the names of the variables that can hold a secret of the flow, never a value. A trigger writer can name them in its file, as GitHub Actions needs it.
- `skein.contract` on the span of every driver call, such as `skein_drivers_model.contract:Model`. Before, only the call of a fake had it. Each driver in `job.json` has the new field `contract_name`.
- `skein.sdk.tracers.SpansLost(reason, count)`: a tracer raises it when its backend will never take some spans. They do not come again, the next ones follow, and the run ends with a warning. `tracing.json` has the new fields `lost` and `lost_reason`.

## 0.9.0

Services, schedules and tracers, and the first version with interface 1. **Every package of steps, drivers, executors or stores must be released again**; see "What a package changes". The flows of a project stay as they are, unless one of the first points under "Changed" is about them.

### Added

- `SERVE … [name]` in `BACKGROUND`: a service, such as a model server, that starts with the run and stops with it. `[services.<name>]` in `skein.toml` says what it is. A line that uses it waits until it is ready; when it ends it is started once more. Problems `P053` to `P055`; failure reasons `service_not_ready` and `service_failed`. `skein plan`, `show` and `config` list the services. `--driver <service>=…` replaces one.
- `skein.sdk.services.Service`, the protocol of a service.
- `START every 5 minutes` and `START every day at 07:30`, built into the core, and `[skein] timezone`. Skein has no clock: a trigger writer makes the file for a system that has one.
- `{last.started}`, `{last.finished}` and `{last.run}`: the newest run of this flow that passed.
- Trigger writers as packages: the entry point group `skein.triggers`, with the protocol `Trigger` in `skein.sdk.triggers`. The core has the writer `crontab`, which only makes text. `Skein.triggers(names)` gives the files. Problems `R011` and `R012`.
- Tracers as packages: the group `skein.tracers`, with the protocol `Tracer` in `skein.sdk.tracers`. `[tracing] use` chooses one; the core has `file`. A process beside the engine sends the spans, so a tracer never fails or slows a run.
- `capture = "meta" | "full"`, a setting of every binding: whether the trace has the content of its calls. The default is `full` for the contract `model`. Without a tracer nothing is kept.
- Records in `calls.jsonl` have `tries`, `content`, `result_bytes`, `flags` and `once`.
- `skein.testing`: `service_contract`, `trigger_contract`, `tracer_contract` and `EchoService`.
- `skein docs` writes a page for each executor, store, tracer and trigger writer of a package.
- A duration may use `seconds`, `minutes`, `hours` and `days`, and a duration parameter takes a text such as `2 h` from a reference.
- `examples/service` and `examples/schedule`.

### Changed

- `last` is a reserved word, and so is the new keyword `SERVE`. A line with the name `last` or `serve` is `P011`: give it another name.
- When steps of two packages fit a line, the order of `[use] steps` no longer chooses. The step whose drivers take the bindings of the `WITH` lines is taken, then the one with the longer sentence; otherwise the line is `P052`, which says how to choose.
- A line with `ONCE` that failed keeps no record when every driver call of the attempt was `read_only`: nothing happened, so the next run does it.
- The interface is 1. The core refuses a package of interface 0 with `R008`.
- `skein lint`: `L004` asks for `skein>=0.9,<2` or a part of it, and `L002` compares only the two places of the version.

### Fixed

- `waited_s` of a call that waited for `max_concurrent` includes the time that it took to take its slot. The limit itself always held.

### What a package changes

1. `SKEIN_INTERFACE = 1` in its top-level `__init__.py`.
2. The dependency `skein>=0.9,<2`.
3. No setting of its own named `capture`; the core has it now (`L028`).
4. Then `skein lint`, its tests, and `skein docs`.

[docs/18](docs/18-interface-and-packages.md#from-interface-0-to-1) has the details and says what is frozen in interface 1.

### Known limits

- The service of an engine that was killed runs until the run is resumed. When nobody resumes it, stop its job yourself.
- Cron cannot do every interval: it must divide an hour or a day. The writer refuses others.

## 0.8.2

The engine works anywhere too. The language does not change, and a run that waits since 0.8.1 can be resumed.

### Added

- `skein run <flow> --on <instance>`: plans here, puts the project and the inputs into the run store, submits the engine as one job and prints the run id. `--wait` alone follows the run and returns its exit status. The run has the status `submitted` until the engine begins, and `skein runs --status submitted` lists such runs. `P051` says why an instance cannot do it.
- Local input files for lines elsewhere: each file or folder that a line on an instance with `store = "sync"` reads goes into the store once, under the hash of its content. `skein plan` shows what will be sent, with sizes.
- `skein resume <run>` on a computer that never saw the run: it comes from the store. `skein resume --on <instance>` goes on with an engine that is a job.
- `skein runs`, `show`, `export`, `rerun`, `last` and `run://` inputs see the runs of every computer that uses the store.
- `skein config` lists the secrets of each executor instance and where they come from, never a value.
- An optional secret setting of a driver that only the platform has reaches the driver, when the table `secrets` of the instance names it.
- `examples/remote_store`: a project with a store and a worker elsewhere, without a network.
- Python: `Skein.run(on=, follow=)` and `Skein.resume(on=, follow=)`.

### Changed

- A job has the settings of the tags of its line in `StepJob.options["settings"]`; an executor reads them there and not from its instance.
- `run.json` of a run in a remote store has `origin`: the folder of the project where the run started. A copy of the project has the same step ids and plan hash for that run.
- `inputs.json` names a file of the project by its path in the project. Older files are still read.

### Fixed

- A command says why the store refused the run, with its secrets masked, and ends with exit status 4. Before, it ended without the reason.

### Known limits

- The core deletes nothing from the store: `inputs/` and `snapshots/` stay until a lifecycle rule of the store removes them.
- A run whose engine job never begins stays `submitted` when nobody follows it.

## 0.8.1

Requests of the driver and step packages. A package made for 0.8.0 works as it is.

### Added

- `Driver.secret(value)`: a driver tells about a secret that it made, such as the token of a GitHub App. From then on the job masks it like a secret from the environment. `skein config <binding> --probe` does too.

### Changed

- A line with `ONCE` and a value keeps its record when it fails and nobody knows whether the thing happened: its step is not safe to repeat, and its last driver call failed with the kind `timeout` or `unavailable` without `sent: false` in the data of the error. The line fails with the reason `interrupted`, later runs stop at it, and `skein once forget` frees it. Before, the record was removed, and the next run could send a message twice. A route or handler that looked for `timeout` or `unavailable` of such a line now finds `interrupted`.

### Fixed

- `skein lint` takes about a second for a contract with 1300 to 2000 capabilities. It took minutes and ended with `L003`.
- `L013` accepts the output types `object` and `Folder`, which docs/05 lists.

## 0.8.0

Runs whose jobs work anywhere. The language does not change. With a folder as the store and the `local` executor a run leaves the same files as before.

### Added

- Run stores as packages: the entry point group `skein.stores`, with `RemoteStore`, `RemoteRoot` and `StoreError` in `skein.sdk`. `[store] url`, `binding` and `cache` in `skein.toml` choose a store, its settings and the local folder of its runs. A store that cannot be opened is `C009`.
- The journal of a run in a remote store, in segments that only one engine can write, and a lock with a time limit for the engine. An engine that finds the segment of another one stops with exit status 4.
- Per executor instance: `store = "direct" | "sync"`, `project = "mounted" | "image" | "snapshot"`, and a table `secrets`.
- Workers without a shared folder (`sync`): they fetch their job and its inputs from the store and send back what they made. The records of `ONCE` are in the store then.
- `project = "snapshot"`: the project goes into the store as an archive, without what `.gitignore` leaves out. A worker in an image that was built for another `uv.lock` (`SKEIN_LOCK_HASH`) refuses the job.
- `Executor.check_secrets` and `Executor.address`, with defaults in `BaseExecutor`. Before a run starts each instance is asked for the secrets of its lines: `P048`, `P049`. `P050` is an executor with `sync` and a folder as the store.
- `BaseExecutor.worker_command`, `worker_env`, `worker_secrets` and `worker_variables` for executor packages.
- In a job's `options`: `store`, `project` and `frame`.
- `skein.testing`: `store_contract`, `executor_contract`, `MemoryStore` (`memory://`), `RemoteTestExecutor` (type `remote-test`), and the variables `SKEIN_TEST_STORE` and `SKEIN_TEST_EXECUTOR` for a whole suite.

### Changed

- The command of a worker is `python -m skein.worker --store <url> --access <direct|sync> --job <run id>/<folder of the job>`. The form of 0.7 still works.
- An executor whose constructor refuses its options is `R005`, and a type that cannot be loaded is `R007`. Both ended in a traceback before.

## 0.7.1

Additions for packages of drivers, executors and stores. The language does not change, and a package made for 0.7.0 works as it is.

### Added

- `skein lint` accepts a package that holds only shared code: `library = true` under `[tool.skein]` in its `pyproject.toml`.
- `skein lint`, rule `L003`: an entry point in `skein.executors`, `skein.stores`, `skein.tracers` or `skein.triggers` counts, and is loaded. It must name a class.
- `DriverError(..., data={...})`: facts for the step that catches the error, as `error.data`. The call record has them as `error_data`, masked.
- The kind `not_found` of a driver error. It is not retryable.
- A secret setting that may be absent: `token: str | None = setting(None, secret=True)`.
- `setting([], variables=True)` marks the setting in which a binding names variables of the environment, as `NAME` or `NAME:secret`. They reach the worker, and the secret ones are masked. One that is not set is `P017`.

## 0.7.0

`skein migrate with` and `skein migrate requires` change a project from an older version. A run that was paused before needs `skein resume --force`.

### Changed

- `WITH <free text> [binding]` replaces `WITH <driver> = <binding>`. The planner finds the driver of the step that the binding fits. The old form is `S070`; a binding that fits no driver, or more than one, is `P045`.
- `REQUIRES <free text> [tag] AND [tag]` under `FLOW:`, a scenario or a step line replaces the tag lines above them. A tag line is `S040`.
- `ONCE`, `NEEDS`, `REQUIRES` and `SERVE` are reserved words (`P011`). `SERVE` is read, and has no effect yet.

### Added

- `ONCE <free text> {value}` does a line once for a value, in every run of the flow. Under the title of a scenario it covers a call, or each pass of an outline. The records are in `once/` of the run store. A line that another job started, and that is not known to have ended, fails with `interrupted`.
- `ONCE` without a value says that a line is not safe to repeat, or takes the natural key of the step: `once="{to} {subject}"`.
- `skein once list` and `skein once forget`; `Skein.once_records()` and `Skein.forget_once()`.
- `ctx.once_key` in a step and `self.once_key` in a driver: the hash of what is done once.
- `[project] name` in `skein.toml`. It is part of the key of `ONCE`; without it, the name of the folder is.
- `NEEDS {a} because {b}`: the inputs of a scenario. Each `RUN` and `GO` gives them (`P046`), and the scenario reads nothing else of its callers (`D015`).
- `using="[writer] writes and [judge] checks"` on a step with two drivers of one contract, and a `WITH` line that reads the same.
- `skein plan` says where each tag of a line comes from. `skein scope` lists the inputs of a scenario and the codes of a step.
- The example `examples/tickets/`.

### Fixed

- A folder of one project no longer hides a module of the next one in the same process.

## 0.6.1

### Fixed

- `skein migrate flow` also changes the folder in a command, such as `skein run features --all`.

## 0.6.0

`skein migrate flow` changes a project from an older version.

### Changed

- A flow file starts with `FLOW: <name>`. `FEATURE:` is refused with `S063`, and the message names the command.
- The folder of the flow files is `flows/`, and its setting is `flows` under `[skein]`. `features` there is `C002`.
- `skein runs summary --flow` replaces `--feature`.
- In Python: `run_flow` and `plan_flow` replace `run_feature` and `plan_feature`; `Skein.flows()` replaces `Skein.features()`; `resolve_stop(flow=…)` replaces `resolve_stop(feature=…)`.
- The messages, the documents and the wiki say "flow". The records of a run and the JSON output keep the key `feature`, so older runs can still be read.

### Added

- `skein migrate flow [project]`. Runs made before it can still be found, resumed and run again.

## 0.5.9

### Fixed

- `ALLOW {3} failures` is an error, as docs/20 says: a word in small letters is text. It was read as `FAILURES`.

## 0.5.8

### Fixed

- An output with a rule string without `required`, such as `number|min:0`, may be `None`, as docs/05 says. It failed the line with "must have type float".

## 0.5.7

### Added

- A line that fits a sentence and a longer form of it means the longer one (`… as one of {labels}` and `… as one of {labels} at {min_confidence}`). It was `P001`.
- A parameter of the type `any` takes text with values in it, such as `bug, {input.other}`.

## 0.5.6

### Added

- The parameter type `any`: a literal is text, and a reference keeps its type. A step can take a list of labels as text, from `[config]` or from a file.

## 0.5.5

### Fixed

- A step with `schemas` runs with a driver object, such as `fake(Model)` of a test. It was refused with `P039`, because the class was looked for by its name.

## 0.5.4

### Added

- `optional_drivers` of a step: names of its `drivers` that a project need not bind. `"decide" in ctx.drivers` says whether one is bound. `skein catalog` and the wiki pages show it.

## 0.5.3

### Changed

- `skein lint packages/*` and `skein docs packages/*` leave out a `README.md` in that folder.

## 0.5.2

### Fixed

- `skein lint` and `skein docs` read the folder of the package itself when its entry point names the contract of another package. They read the other package before, so `L002` compared the wrong versions and the implementations were not checked.
- `L025` allows an import of the package whose contract the driver implements.

## 0.5.1

### Fixed

- With parallel branches, `resume` and `rerun` resolve the driver settings of every branch that goes on. A line of another branch could run with the defaults.
- After Ctrl-C, `resume` runs a safe step again, and `--rerun-interrupted` any step. The run failed before.
- A resumed `WAIT` line keeps the metrics and tokens of its earlier checks.
- `skein rerun` does not write into the files of the old run when a line had one try before the cut and one after it.
- A capability that calls another one of its driver is tried `call_retries` times, not that many times squared.
- `skein config <binding> --probe` masks every column, and what the driver prints. `self.log` is set during a probe.
- The project's own check of its settings runs when a secret has no value.
- A scripted error of a fake that `skein.toml` binds is not tried again.
- `skein resume` keeps the `--max-parallel` of the run.
- `SIGTERM` ends a run like Ctrl-C: its jobs stop and it can be resumed.
- `branch` in `calls.jsonl` is null outside parallel branches, as documented.
- `skein rerun` refuses a changed `PER` line before the cut (`P035`). A run of 0.5.0 or older with an outline before the cut is refused too.
- A resumed outline does not index its list file a second time.

## 0.5.0

### Added

- `contract_suite(..., samples=...)` gives the values of parameters that a contract's `precheck` checks; `skein lint` reads them from `samples:` in the fixture.
- `skein config <binding> --probe` tries a driver binding with real calls, when its class has a `probe`.
- A setting may have the type `dict[str, Any]`: any JSON object.

### Fixed

- A fake records a call whose argument is a dataclass instance. It failed before.
- A fake builds a declared tuple, with the dataclasses in it, from a scripted list.

### Changed

- The executor interface has `wait_any(handles, timeout_s)` and `max_jobs`. An executor that builds on `BaseExecutor` gets both.
- The engine runs a plan as branches, each with its own frame stack. A kind gives its work as a generator of requests. Nothing changes for a feature.
- Every record of the journal, `job.json` and the records of `calls.jsonl` have `branch`. A journal without it belongs to one branch, `root`.
- `IN PARALLEL {n}` under `PER` runs up to `n` passes at the same time. `[skein] max_parallel` and `skein run --max-parallel N` limit the jobs of the whole run.
- Resume goes on with every branch of a run from its own last record; passes that ended do not run again.
- `IN PARALLEL` at the end of a scenario lets its `RUN` start it while the lines below go on. `AFTER [S] AND [T]` lets a scenario wait for such runs and read their outputs. The run summary lists what ran at the same time. `AFTER` is a reserved word now, so no line can have the name `after`.
- Every driver binding has the setting `max_concurrent`: at most so many of its calls run at a time, over all runs of the project. The call record says how long a call waited.
- `--to` and `--pause` work with parallel branches, and the pause prompt names the branch. `rerun --from` a line that ran on a branch is refused; rerun from the `RUN` line.
- `skein show` puts the lines under their branch, and `--json` lists the branches. Each branch has a span id.

## 0.4.0

No workaround twice: the limits found in real projects are fixed at their cause.

### Added

- `skein check --json` and `skein plan --json` print the problems as one object; `skein scope <feature> <line>` and `Skein.scope_at` give the names a reference may use at a position.
- `config/schema.py` gives `[config]` types, defaults, checks and secrets; `skein config config` lists them. Settings may have the type `list[dict[str, Any]]`.
- `--input name=run://last/<feature>/<name>` takes a value or file that an earlier run returned.
- `skein run --json` prints one JSON object about the run, and `skein runs summary` compares runs in a table or as JSON.
- A driver binding can take its settings from another one: `extends = "<binding>"`.
- Every driver call is recorded in `calls.jsonl` of its job, with its duration, outcome, retries and tokens (`Driver.usage`). `skein show` has them per line and in total, marks a line that passed after a driver error, and `skein run --strict` gives such a run exit status 5. The metrics have the new names `driver_calls`, `driver_error_lines`, `input_tokens` and `output_tokens`, and `driver_errors.<kind>` now also counts errors a step caught.
- A step can declare the JSON schemas it sends to a model (`schemas=`). `check`, `plan` and `run` give them to the bound driver's `precheck` before any job (`P039`); a step that sends one without declaring it is the warning `R010`.
- A `file` parameter may be a URI, such as `s3://bucket/key`, when a package has a source plugin for its scheme (entry point group `skein.sources`). Core checks that the object is there and puts its fingerprint into the cache key; the step reads it through a driver.
- The run summary says why a failed run failed.
- `skein run` folds the output of each line in the logs of GitHub Actions and GitLab CI; `--ci-sections` chooses or stops it.
- `skein export <run> <dir>` copies the returned values of a run, and with `--include` its outputs, logs, journal and plan, into a folder or one archive. `skein run --export <dir>` does it when the run passes; `Skein.export` is the same in Python.
- `RETURN {a} AS [x] AND {b} AS [y]` returns named values; the caller reads `{res.x}` and `{res.y}`, and an outline gives one list per name. The summary and `skein show` print what the first scenario returned, and `run.json` keeps it as `returned`.
- The built-in step `WHEN pick {ticket.company}` takes one value, so that a route can test it: `ON [company = Visa]`. A step may declare an output of any JSON type with `object`.
- Fields of rows may stand inside a longer text in a step parameter or a table cell: `{ticket.subject} / {ticket.issue}`. The worker fills the text.
- `skein check` and `skein plan` warn (`R009`) when a step file imports another step file; shared code belongs in `steps/_<name>.py`.
- A step can take a whole folder: the parameter type `{name:folder}` and the value `Folder`, which is also an output type. The result cache follows the content of the files in it.
- `Result.fallback(outputs, reason)` lets a line go on with a safe value, also from `on_failure`; `ON [fallback]` routes on it, and the metric `fallbacks` counts it.
- The core makes a failed driver call again when that is safe: the settings `call_retries` (default 3) and `call_retry_max_wait_s` (default 60) of every binding, the metric `driver_retries`, and the lint rule `L028`.
- A contract may define `precheck(capability, params)`; the core calls it before every capability call, of real drivers and fakes. `@capability(answer_schema="schema")` makes a fake check its scripted answer.

### Changed

- `docs/20-language.md` is the whole specification of the language, with every problem code; `docs/04` keeps the ideas and the rules.
- **Breaking:** feature files have the extension `.skein`; `.feature` is refused. `skein migrate extension` renames the files of a project and the mentions of them. Runs made before still resume.
- A run whose input files, folders or URIs changed while it ran now fails with reason `input_changed`; `[skein] input_changed = "warn"` makes it a warning.
- `job.json` has a W3C `traceparent`, and `run.json` the `trace_id`.
- **Breaking:** a run that passes although a pass of an outline failed has exit status 5, "passed with problems"; it was 0. The `RUN` line of an outline whose every pass failed now fails (`all_passes_failed`). `ALLOW {3} FAILURES` or `ALLOW {5%} FAILURES` under `PER` says how many may fail. `ALLOW` is a reserved word. `skein run --all` exits with the most severe status, in the order 0, 5, 3, 1, 2, 4.
- A doc string may hold references: `The policy of {ticket.company}.` Text that looks like a reference, such as `{name}`, is now one; write `{{name}}` for the text. Other braces, such as JSON, stay text.
- The result cache follows the code of a step: a change of its file, of a project file it imports or of its package version is a miss. `skein show` says why an earlier result was not used.
- An input file is hashed once per run for the result cache, and not read again while its size and time are unchanged. `skein run --rehash` reads it again.
- A line that a driver error fails has the kind of the error as its reason (`rate_limit`, `timeout`, `unavailable`, `auth`, `invalid_request`, `refusal`); the reason was `error` for all of them. The message is unchanged, and `retry_on = ["error"]` still covers them. New: `DriverError(kind=, retry_after_s=)`, `ModelRefusal`, and the metric `driver_errors.<kind>`.
- `skein.cli` and `skein.api` are packages; the run-control code is in `skein/cli/controls.py` and `skein/api/controls.py`. No name changes; behaviour is the same.

**What to do when you upgrade:**

| Change | Who notices | What to do |
| --- | --- | --- |
| Exit status 5 for a run with failed passes within the allowance | CI jobs that expect 0 | Allow exit 5 (`allow_failure: { exit_codes: 5 }`), or add `ALLOW` and fix the failing rows |
| An outline `RUN` line where every pass failed now fails | Features that relied on it passing | Add an `ON [failed]` route |
| A step's description is its first paragraph, which changes `step_hash` for steps with a wrapped first sentence | `resume` of runs started before 0.4.0 | `resume --force`, once |
| Cache keys include code identity and input fingerprints | Every cached result | The first run after upgrading misses the cache once |
| `DriverError` gains `kind` | Drivers outside Skein | Nothing; `retryable` alone keeps working |
| A failure caused by a `DriverError` has `reason = <kind>` (the old reason moves to `message`) | Scripts that read `reason` in `result.json` or `show` | Read `message`, or match on the kind |
| `skein check` passes with a missing secret | Scripts that used `check` to test secrets | Use `skein config <binding>` |
| `ALLOW` is a reserved word | A scenario, `AS` or `PER` name `allow` | Rename it |
| Feature files end in `.skein`; `.feature` is refused | Every project and script | `skein migrate extension` |
| A run folder's steps record no driver metrics of their own (`model_calls` and friends become the core's `driver_calls`, `input_tokens`, `output_tokens`) | Scripts that read step metrics | Read the new names |

### Fixed

- `skein show` of a rerun counted its time from the old run's start; the copied `run.started` now has the rerun's own start time.
- `skein show <run> <line>` named a project step by its private module id (`_skein_project_<hash>:double`); it now shows `steps/s.py:double`. `--json` has the full `step_id`.
- After `skein rerun --from`, the console printed `line <n>: resumed …` for the line before the cut, which did not run again; it now prints `line <n>: kept from run <old id>`, and `skein show` marks the copied executions `kept`.
- `skein rerun --from` copied the context snapshots byte for byte, so they kept the old run's `run_id`; they now carry the new run's id.
- A step's description is the first paragraph of its docstring, its lines joined with spaces; it was the first line only. This changes `step_hash` for steps whose first sentence goes over a line: a run started before needs `skein resume --force`, once. `skein describe` shows the whole docstring.
- A CSV or TSV field may hold line breaks: an outline over such a file runs one pass per record. The copy that indexing makes of a CSV or TSV file is JSONL, so `Rows.format` is `jsonl` for it. `skein.rows.csv_records` reads such files in a step.
- An input, a config value or a path in a feature may name a file anywhere the user can read, not only inside the project. A missing or unreadable one is `P037` before anything runs; `P024` is gone.
- Settings are resolved only for the drivers of the lines a run can reach, and never for a binding a fake replaces. `skein check` and `skein plan` report a secret without a value as a warning.
- `--driver name=fake:FILE` works on a binding without `contract`: the contract is that of the class its `use` names.
- The project is found from the path as given, without following links; `--root <folder>` on every command that works in a project names it.
- `skein lint <file>` exits 2 and names `skein check`.
- A job costs the same in a long run as in a short one: the worker finds its job without a scan, imports less, and loads only the file of its step.

## 0.3.0

Run controls and command packages ([docs/21](docs/21-run-controls.md)). The feature language, the step contract, the drivers' contract and the interface number (0) do not change; runs made by 0.2.x resume as before.

### Added

- Stops: a line number or a key names a step or `RUN` line; `P033` (no such line, the hint lists the keys) and `P034` (a line the engine does not execute). `line_hash` for every line in `plan.json`, not part of the plan hash.
- `skein run --to <stop>` and `skein resume --to <stop>`: pause after the line has run for the first time (exit 3, `run.paused` with `stop`, `run.json` `stopped`); `controls` in every `run.json`; `Skein.run(..., stop=)`, `Skein.resume(..., stop=)`, `Run.stopped`, `Skein.resolve_stop`, `skein.model.controls.Stop`.
- `skein run --pause` and `skein resume --pause`: one line at a time; in a terminal, Enter, `c`, `s` and `q`; without one, exit 3 after each line; inside an outline, only in pass 1.
- `skein rerun <run|last> --from <stop>`: a new run that reuses an old run up to the first time a line started; `P035` for a line before the cut that changed; `rerun_of` in `run.json`; `Skein.rerun`.
- `skein show [<run|last>] [<stop>] [--pass N] [--log] [--json]`: what a run did, or one line in full; `Skein.show`, `Shown`; `skein resume last`.
- Command packages: the entry point group `skein.commands` and `skein.sdk.Command`; `skein --help` lists the added commands.

## 0.2.2

The interface stays 0 (see `docs/DECISIONS.md`).

### Added

- Drivers declare their optional features: `Driver.features`, read by a step as `ctx.drivers.<name>.features`, and lint rule `L027` that checks them. `skein-drivers-model` 0.2.0 needs it.

## 0.2.1

The language of 0.2.1 ([docs/20](docs/20-language.md), now held by
[docs/04](docs/04-flow-language.md)). The interface stays 0 (see `docs/DECISIONS.md`).

### Added

- `skein.rows`: `index(path, out_dir, format="")` and `read(rows, start, stop)` for CSV, TSV, JSONL, JSON, YAML and text list files, `FORMATS`, `format_of`.
- Data tables under a step line (`| … |` rows; `S077`, `S078`); the step receives `table: list[dict]`; `P030`.
- Root lines (the main flow under `FEATURE:`, the scenario `(root)`), continuation lines, marked places (`{…}` values, `[…]` names), `SCENARIO OUTLINE` with `PER [x] IN {source}` and its sub-lines `IN BATCHES OF`, `IN CHUNKS OF`, `SAMPLE`, `STOP ON FAILURE`; conditions `[failed]`, `[name]`, `[!name]`, `[<n>]`, `[output <op> value]`; caps written in the `GO` line (`AT MOST N TIMES`). Codes `S069` to `S078`.
- `@start`/`Start`, `@given`/`Given`; `GIVEN`, `WHEN` and `THEN` all match task steps.
- Scopes and keys: line names are local to their scenario, the root scope is visible everywhere, `{scenario.name.output}` reads another scenario; `D011`, `D012`, `K009`, `K010`. `Run.outputs(key)`.
- An outline over a list, a `Rows` value, a list file (indexed by a job of the built-in step `IndexRows`) or bytes; a failed pass is recorded and the next pass runs; `rejected.jsonl`, written by a job of `WriteRejected`; the outputs `results`, `failed`, `rejected`, `rows`; the run-log record `pass.finished`. The engine writes no data.
- `{x}` and `{x.field}` of rows, read by the worker of the step (`$row`); `D013`, `D014`.
- `SAMPLE <n>`, `skein run --sample <n>`, `Skein.run(..., sample=)`, `run_feature(..., sample=)`.
- Validation rules: `rules=` and rule strings in `outputs=`, checked and converted by the worker; `skein.sdk.rules`; `P031`.
- The result cache: `cache=True` on a step, `<runs>/.cache/`, `[skein] cache`, `skein run --no-cache`, `skein cache clear`, `Result.cached`; `P032`.
- `scripts/migrate_features.py`: rewrites features (and the feature text of Python tests and the examples of Markdown docs) from the syntax of 0.2.0.

### Changed

- **The feature language.** Keywords are written in capitals (`FEATURE:`, `SCENARIO:`, `START`, `GIVEN`, `WHEN`, `THEN`, `AND`, `RUN`, `GO`, `AS`, `ON`, …); a keyword in other letters is `S069`. Control lines and sub-lines read only their marks. **Migration:** run `uv run python scripts/migrate_features.py <folders>`; it prints each place it could not convert (a scenario run by an `Each` line and also elsewhere, feature text inside an f-string). A reference from one scenario to a line of another that is not the root scope now needs the scenario's name (`D012`), and step classes made with `@when` as triggers become `@start`.
- A failed pass no longer fails the `RUN` line unless the outline says `STOP ON FAILURE`; `IN BATCHES OF` is optional (1 by default).
- The catalog and the wiki group steps by kind and show keywords in capitals; the run log's `keyword` is in capitals.
- The plan hash of 0.2.1 differs from that of 0.2.0: a run started on 0.2.0 cannot be resumed on 0.2.1.

### Removed

- `Each`, `Keep going`, `On fail go to:`, `On … go to:`, `Go to:`, `Run "…"`, `As:`, `Fail with`, `, at most N times`, `{each.x}` and every keyword of 0.2.0 in other letters (`When`, `Then`, `Feature:`, …). `CodeCondition` and `OutputCondition` (one `Condition` now). The codes `S020` and `S033`.

## 0.2.0

Driver settings, core services and the run log
([docs/17](docs/17-settings-and-services.md), [docs/18](docs/18-interface-and-packages.md)).

### Added

- Typed driver settings: `Settings` and `setting()` in `skein`, a nested `Config` class on a driver implementation, `Driver.settings()`. The settings of a binding are read from `config/drivers/<binding>.yaml`, then `SKEIN_DRIVERS__<BINDING>__<FIELD>`, then the default; secrets only from the environment. `[skein] config` names the folder. Plan problems `C003` to `C007`.
- Services on a driver: `self.config`, `self.log`, `self.metrics` and `self.project_root`, set by the worker before a capability runs; a driver's metrics are summed into the run's.
- `StepLog` (`ctx.log` and `self.log`): `debug`, `info`, `warning`, `error`, `exception` and `bind`, with `%` arguments and keyword fields; each call also writes a record with every base field to `step.jsonl`, masked. `StepJob.log_context`.
- The run log: one JSONL file per run at `<dir>/<feature>/<run-id>.jsonl` (default `logs/`), with core records (`run.started`, `run.resumed`, `step.started`, `step.finished`, `run.paused`, `run.finished`, `log`) and each job's records, copied when its result is read. `services.log` settings `dir`, `level`, `fields` and `sink` (a `LogSink` class). `run.json` has `log`.
- `skein config [address] [--json]`; the settings of each implementation in `skein list drivers`; `run_feature(..., settings=...)`, `Run.log` and `skein.testing.driver_for_test`.
- `skein.INTERFACE = 0`, printed by `skein --version` as `skein 0.2.0 (interface 0)`; a package declares `SKEIN_INTERFACE`, and a missing or different number is `R008`.
- `skein lint <folder>... [--json]`: the rules `L001` to `L026` for step and driver packages.
- `skein docs <folder>... --out <dir> [--check]`: the wiki pages of a package, deterministic, with `<page>.extra.md` notes.

### Changed

- The sample package declares `SKEIN_INTERFACE`, registers its three driver contracts, describes every parameter, gives an example for every step and has `tests/` and `wiki/` folders, so it passes `skein lint` and `skein docs --check`. Its dependency is `skein>=0.2,<1`.
- `Settings` checks every field before it applies `dataclass`, so the `TypeError` naming the class and the field comes first on every Python version, including 3.14 and later, where annotations are evaluated lazily. `.python-version` holds `3.12`.
- Loading a project's step sources no longer compares each loaded module with every project root seen before using `pathlib`. Behaviour is unchanged.

## 0.1.2

`Each` over large sources ([docs/19](docs/19-large-sources.md)).

### Added

- `Rows`, `Slice` and `Chunk` values in `skein`, the parameter types `rows`, `slice` and `chunk`, and `Rows` as a step output.
- The sub-lines `In batches of <n>` and `In chunks of <size>` under `Each`, with the problems `S038` and `S039` and a `D004` for a slice or chunk parameter fed by anything else.
- `Each` over a `Rows` value passes slices and over a `File` passes chunks; the engine holds the source, never the items, and records it in the first `call` record.
- `RunStore.clone(path, to)`: a byte source is cloned into the run store where a copy-on-write clone is free (`FICLONE`, `clonefile`), and its size and modification time are recorded.
- Resume rebuilds a rows or bytes source from the journal, between passes and inside one.
- The `results` of every `Each` line are capped at `max_output_bytes`.

## 0.1.1

Fixes only.

### Fixed

- Secrets are masked as values, not as JSON text: quotes, backslashes, newlines and non-ASCII characters no longer escape masking.
- URL-safe and unpadded base64 and JSON-escaped forms of a secret are masked, and so are metric names.
- A multi-line secret printed line by line is masked.
- `DriverStore` writes UTF-8 JSON and masks stored values.
- The run lock is decided by `flock` alone: an empty lock file or a recycled pid no longer blocks a run.
- `skein resume` takes the lock before it reads `run.json` and the journal.
- `skein resume` on a missing, empty or wrongly started journal is a problem (`R006`), not an exception.
- An unknown scenario in a route, `On fail go to:` or the Background handler is a plan problem (`K004`).
- A sub-line under a keyword that does not allow it is a syntax problem (`S034`).
- Loop-cap counters belong to an activation of a frame, so a second `Run` of a scenario counts from zero.
- A route whose cap is used up fails the line before anything of it is committed.
- `check_loops` follows the global handler, and no longer flags a forward route when the way back is capped.
- A badly indented `"""` still opens a doc string.
- A second doc string, Background `On fail` or `With` for one driver is a syntax problem (`S035` to `S037`); an empty second doc string no longer crashes the parser.
- `@needs:` is allowed above a `Watch` line in Background.
- `And` after a line that did not parse repeats that line's keyword.
- A watcher that cannot be built or submitted no longer fails the line; a gate that cannot is a veto. New journal record `watcher.failed`.
- An unknown `{config.…}` key (`D008`), a config or input value of the wrong type (`D009`) and a nested path into an output with no keys (`D010`) are plan problems.
- A `Wait` deadline starts with the line and is journaled before `begin`.
- A check that is not retryable fails the line at once, and every check writes `wait.checked`.
- `Return` of a null value commits `{value: null}`.
- The `skein.drivers` entry points are read and shown by `skein list drivers`.
- `run.finished` is journaled before `run.json` is written; `skein resume` completes a stale `run.json`.
- The local executor finds a worker by its job id when the pid was never journaled, and reads `ps` output without cutting it at 80 columns.
- The inline executor passes the resolved environment to steps and masks with the same values.

## 0.1.0

The first version. It runs flows on one machine.

### Contents

- The feature language: parser, keyword table, references, sub-lines and
  plan checks with problem codes. `skein plan`, `skein check` and
  `skein.lock`.
- Steps written in Python with `@when`, `@then`, `@wait` and `@watch`:
  outputs, codes, hooks, retry, timeouts and `dry_outputs`.
- Five kinds: `start` (`When`), `task` (`Then`), `wait`, `watch` and
  `scenario` (`Go to:`, `Run`, `Each`, `Return`, `Fail with`).
- Two executors: `local` (a worker process per step job) and `inline`.
- Drivers bound by contract in `skein.toml`, with fakes that read scripted
  answers from YAML files.
- The run store under `.runs/`: plan, journal, context frames, step jobs,
  results and logs per attempt.
- Waits that block or pause the run (exit status 3), and `skein resume`
  from the journal, including runs whose engine was killed.
- Dry runs (`--dry-run`) that execute only read-only steps.
- The CLI (`run`, `resume`, `plan`, `check`, `step`, `list`, `describe`,
  `catalog`, `runs`) and the Python API (`Skein`).
- Masking of secrets in logs and results.
- `skein.testing` helpers and the sample package
  in `examples/skein_sample/`.
- A quickstart project in `examples/quickstart/`.
