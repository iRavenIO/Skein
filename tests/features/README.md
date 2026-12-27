# Flow tests

Whole runs with the inline executor and fake drivers. See the [tests overview](../README.md). Files named `test_v<version>_*.py` were added for that version.

## Contents

| Name | What it tests |
|---|---|
| `__init__.py` | Package marker. |
| `conftest.py` | The fixture `sample`: a copy of the sample project. |
| `projects/` | Small flows and steps used by the tests. |
| `support.py` | Shared setup for flow tests: a copy of the sample project and local steps. |
| `test_failure.py` | Bad output, oversized output and retries. |
| `test_flow.py` | Routes, capped loops and repeated steps. |
| `test_planning.py` | Planning of the sample, unknown lines and step precedence. |
| `test_safety.py` | Undeclared capabilities, dry run, untrusted output. |
| `test_v012_clone_chunks.py` | Stage 11, T11.4: a byte source is cloned where free and checked otherwise. |
| `test_v012_each.py` | Stage 11, T11.3: Each over Rows passes slices, Each over a File passes chunks. |
| `test_v012_each_results.py` | Stage 11, T11.6: the results of every outline are capped at max_output_bytes. |
| `test_v012_each_resume.py` | Stage 11, T11.5: resuming a RUN line of an outline over rows, over bytes, and over a list. |
| `test_v012_planning.py` | Stage 11, T11.2: the sub-lines of Each and the types of its source, planned and at run time. |
| `test_v012_values.py` | Stage 11, T11.1: Rows values through the context, the job and the planner. |
| `test_v020_docs.py` | Stage 12, T12.10: the example lines on the step pages run as flows. |
| `test_v020_interface.py` | Stage 12, T12.8: a package of another interface is refused before anything runs. |
| `test_v020_lint.py` | Stage 12, T12.9: a package that passes skein lint runs in a flow. |
| `test_v020_log.py` | Stage 12, T12.6: every run writes one structured run log. |
| `test_v020_rows.py` | Stage 12, T12.11: the two rows of the test matrix that Stage 12 adds. |
| `test_v020_services.py` | Stage 12, T12.4: a driver gets config, log, metrics and project_root from the worker. |
| `test_v020_settings.py` | Stage 12, T12.3: settings in planning, in the job and at the worker. |
| `test_v020_steplog.py` | Stage 12, T12.5: a step and its driver write structured records to step.jsonl. |
| `test_v020_testing.py` | Stage 12, T12.7: the testing helpers: settings=, Run.log, services on fakes. |
| `test_v021_cache.py` | Stage 13, T13.13: the result cache. |
| `test_v021_matrix.py` | Stage 13, T13.14: rows 66 to 75 of the test matrix (docs/12 · The language of 0.2.1). |
| `test_v021_outlines.py` | Stage 13, T13.8: RUN of an outline, rejected passes, pass records, resume. |
| `test_v021_rows.py` | Stage 13, T13.9: an outline over a list file, indexed by a job; row fields. |
| `test_v021_rules.py` | Stage 13, T13.12: validation rules on parameters and outputs. |
| `test_v021_sample.py` | Stage 13, T13.10: SAMPLE and --sample. |
| `test_v021_scopes.py` | Stage 13, T13.7: the root, scopes and keys, end to end. |
| `test_v021_tables.py` | Stage 13, T13.11: data tables under a step line. |
| `test_v030_pause.py` | Stage 14, T14.3: `skein run --pause` and `skein resume --pause` (docs/21). |
| `test_v030_rerun.py` | Stage 14, T14.4: `skein rerun <run> --from <stop>` (docs/21). |
| `test_v030_show.py` | Stage 14, T14.5: `skein show` (docs/21). |
| `test_v030_to.py` | Stage 14, T14.2: `skein run --to` and `skein resume --to` (docs/21). |
| `test_v040_allow.py` | `ALLOW … FAILURES` and exit status 5 (docs/20 · Failed passes). |
| `test_v040_broken_sibling.py` | The worker loads only the file of the job's step; the planner loads every step file. |
| `test_v040_cache_code.py` | A change of a step's code is a cache miss, and `show` names the cause (docs/05). |
| `test_v040_call_retry.py` | A driver call that fails for a moment is made again, before the step fails. |
| `test_v040_calls.py` | Driver calls in a run: records, metrics, `show` and `--strict` (docs/08 · Call records). |
| `test_v040_csv_multiline.py` | An outline over a CSV file whose fields hold line breaks (docs/19). |
| `test_v040_docstring_template.py` | A doc string may hold references (docs/20 · Doc strings). |
| `test_v040_error_kinds.py` | The kind of a driver error is the reason of the failed line, and is counted. |
| `test_v040_export.py` | `skein export` and `skein run --export` (docs/11 · skein export). |
| `test_v040_extends.py` | Two bindings of one driver with one key (docs/17 · One binding from another). |
| `test_v040_fake_contract.py` | `--driver name=fake:FILE` on a binding that has only `use`. |
| `test_v040_fake_settings.py` | A fake needs nothing of the driver it replaces: no contract in `skein.toml`, no key and no settings file, also when `flows/` of a test root is a link. |
| `test_v040_fallback.py` | A step answers with a safe value instead of failing: `Result.fallback`. |
| `test_v040_fingerprint_cache.py` | The result cache follows the content of input files, not their time (docs/05). |
| `test_v040_folder.py` | A step takes a whole folder: `{dataset:folder}` (docs/05 · Parameter types). |
| `test_v040_helpers.py` | Step files share code in `steps/_<name>.py` (docs/05 · Helper modules). |
| `test_v040_input_changed.py` | An input that changed while the run went on (docs/09 · Inputs stay unchanged). |
| `test_v040_input_outside.py` | An input may be anywhere the user can read; Skein never writes there. |
| `test_v040_linked_root.py` | The project is found from the path as given: links are not followed. |
| `test_v040_pick.py` | `WHEN pick {value}`: a route on a field of a row (docs/20 · Pick). |
| `test_v040_project_settings.py` | The typed settings of a project (docs/17 · Project settings). |
| `test_v040_resume_old.py` | Runs made by skein 0.3.0 still resume (tests/data/run-0.3.0). |
| `test_v040_return_named.py` | `RETURN {a} AS [x] AND {b} AS [y]` (docs/20 · RETURN). |
| `test_v040_row_template.py` | Text built from the fields of a row: the worker fills the template (docs/20 · Loop variables). |
| `test_v040_run_inputs.py` | What an earlier run returned, as an input (docs/09 · Results of an earlier run). |
| `test_v040_schemas.py` | Schemas a step declares are checked before a run (docs/05 · Schemas). |
| `test_v040_secrets_reached.py` | Settings are needed only where a run can reach. |
| `test_v040_uri_input.py` | A cached step over a file on remote storage (docs/19 · Remote storage). |
| `test_v050_controls.py` | `--to`, `--pause` and `rerun --from` with branches (docs/21). |
| `test_v050_max_concurrent.py` | At most `max_concurrent` calls of a binding at a time (docs/08 · Calls at the same time). |
| `test_v050_parallel_scenarios.py` | Parallel scenarios and `AFTER` (docs/20 · Parallel scenarios). |
| `test_v050_per_parallel.py` | `IN PARALLEL {n}` under `PER` (docs/20 · Passes at the same time). |
| `test_v050_resume_04.py` | Runs made by skein 0.4.0, whose journal names no branches, still resume. |
| `test_v050_resume_parallel.py` | A run with passes at the same time goes on after the engine was killed (docs/03 · Resume). |
| `test_v051_resume.py` | What a resumed run and a rerun keep of the run before: the settings of every branch, the work that Ctrl-C cut off, the metrics of a wait, and the files of the old run. |
| `test_v054_optional_drivers.py` | A step with a driver that the project need not bind (docs/05 · Fields). |
| `test_v056_any_parameter.py` | A parameter `{x:any}` takes a literal as text and a reference unchanged (docs/05). |
| `test_v058_empty_output.py` | An output with a rule string may be empty, unless the rule says `required` (docs/05). |
| `test_v070_example.py` | The rows 108 to 112 of docs/12, on `examples/tickets`: what 0.7.0 added to the language. |
| `test_v070_needs.py` | `NEEDS` in a run: a scenario gets its inputs from its call (docs/20 · `NEEDS`). |
| `test_v070_once.py` | `ONCE` on a line, over the runs of a project (docs/20 · `ONCE`). |
| `test_v070_once_controls.py` | `ONCE` with resume, rerun and two runs at a time (docs/20 · `ONCE`, docs/03 · Resume). |
| `test_v070_once_scenario.py` | `ONCE` under a scenario title: a call, or a pass, is done once (docs/20 · `ONCE`). |
| `test_v070_with.py` | `WITH … [binding]` in a run: two bindings of one contract. |
| `test_v071_binding_variables.py` | The variables of the environment that a binding names (docs/17 · Variables of a binding). |
| `test_v071_optional_secret.py` | A secret setting that may be absent (docs/17 · Declaring them). |
| `test_v080_engine_job.py` | `skein run --on <instance>`: the engine is a job (docs/16 · The engine as a job). |
| `test_v080_file_store.py` | Stage 19, T19.8: with a folder and the `local` executor a run leaves the files of 0.7.1 and starts nothing more. |
| `test_v080_remote_journal.py` | Runs whose store is not a folder: the store has a record before the engine acts on it, and an engine stops when another one went on (docs/09). |
| `test_v080_resume_remote.py` | `skein resume` of a run that is only in the store: on another machine, or in a new folder (docs/03 §7, docs/16 · Resume on another machine). |
| `test_v080_secrets_there.py` | Stage 19, T19.8: each executor is asked for the secrets of its lines (`P048`, `P049`), and a folder does not serve workers elsewhere (`P050`). |
| `test_v080_staging.py` | Local input files for a line whose worker shares no folder with the engine (docs/16 · Input files). |
| `test_v081_made_secret.py` | R10: a token that a driver makes while a step runs is nowhere in the run folder or the output. |
| `test_v081_once_unknown.py` | R13: the record of `ONCE` after a failure whose outcome is not known, for each kind of failure. |
| `test_v082_example.py` | `examples/remote_store`: a run in a store, with its engine here and as a job. |
| `test_v082_job_settings.py` | Every job has the settings it runs with (docs/16 · Executor instances, rule 3; R14). |
| `test_v082_refused_store.py` | A command says why the run store refused the run (R15). |
| `test_v090_examples.py` | The rows 113 to 116 of docs/12, on `examples/service` and `examples/schedule`: what 0.9.0 added. |
| `test_v090_last.py` | `{last.started}`, `{last.finished}` and `{last.run}` (T20.6). |
| `test_v090_services.py` | The services of a run: ready, slow, dead, paused, resumed, on another instance (T20.3). |
| `test_v090_tracing.py` | The spans of a run go to a tracer: with a folder and a remote store, after a resume and a rerun, and when the tracer fails or hangs (T20.8). |
| `test_v092_service_variables.py` | The variables of the environment that a service names (docs/17 · Variables of a service; R26). |
| `test_v0100_look_run.py` | What `skein run` shows to a person and to a program: rows, end lines, a failure, a wait (T22.5). |
| `test_v0100_matrix.py` | `OTHERWISE` for each kind of line, call and scenario: it passes, skips or fails, in the same run, a later run and a resume, with and without `ONCE` (T21.12). |
| `test_v0100_once.py` | `OTHERWISE` under a line and a scenario with `ONCE`: a lost answer, a known failure, `the line is done again`, a resume after every record (T21.10). |
| `test_v0100_otherwise.py` | `OTHERWISE` under each kind of line: the step passes, skips or fails; gates, hooks, watchers, routes and handlers (T21.4). |
| `test_v0100_otherwise_resume.py` | The same lines, stopped after every record of the journal and resumed (T21.4). |
| `test_v0100_scenarios.py` | `OTHERWISE` under a `RUN` line and at the end of a scenario: the order, passes, parallel scenarios, a resume after every record (T21.8, T21.9). |
| `test_v0100_settled.py` | What a reader sees of a failure that an `OTHERWISE` settled (T21.6, T21.9). |
| `test_v0110_moved.py` | A stopped run goes on in the same project at another path. |
| `test_v0110_part.py` | `skein part start`, `next`, `end` and `list`. |
| `test_v0110_parts_list.py` | `Skein.parts` and `[ci] together`. |
| `test_v0110_conformance.py` | Flows run whole and in parts are the same run. |
| `test_v0110_behind.py` | A job done again does nothing only when the run reached its stop. |
| `test_v0110_changed_step.py` | A resume is refused when the values or outputs of a step have changed. |
| `test_waiting.py` | Wait in block and exit mode, timeouts, resume. |

## Use

```console
uv run pytest tests/features/test_flow.py -q
```

Use `copy_sample`, `feature` and `local_steps` from `support.py` to write a new case.

## Dependencies

- `skein`, `skein_sample`, [tests/support](../support/README.md) and `tests/data`.

## Rules

- Every row of the test matrix in [docs/12](../../docs/12-testing.md) without the mark (smoke) has a flow test.
- A test works on a copy of a project, never on the committed one.

## Test

```console
uv run pytest tests/features -q
```
