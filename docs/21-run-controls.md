# 21 · Run controls and command packages

| Command | What it does |
|---|---|
| `skein run <flow> --to <stop>` | runs until a line has run, then pauses the run |
| `skein run <flow> --pause` | pauses after every line; in a terminal, asks what to do next |
| `skein rerun <run> --from <stop>` | a new run that reuses an old run up to a line, and runs from that line again |
| `skein show <run> [<stop>]` | what a run did, or everything about one line of it |
| entry points `skein.commands` | other packages (such as `skein-tools`) add commands to `skein` |

Why: a person writing a flow tries it one part at a time. Before 0.3.0 the only ways were the whole run, `--sample`, `--dry-run` and `skein step` for one line alone. With a paid model behind every line, running the whole flow again after a change to its last line wastes time and money.

## Stops

A **stop** names one line of the flow. It is written in one of two ways:

| Form | Example | Means |
|---|---|---|
| a line number | `12` | the line that starts on line 12 of the flow file |
| a key | `kind`, `triage_ticket.kind` | the line whose `AS [name]` gives that key; a scenario-local name is written as in references, `<scenario_snake>.<name>` ([20 · Scopes](20-language.md)) |

The planner resolves a stop against the plan, before anything runs. A stop must be a line the engine executes: a step line (any keyword of a step kind, `START` included) or a `RUN` line. A continuation line (`AS`, `ON`, `PER`, …) names the line it belongs to. Problems, exit 2, nothing runs:

| Code | When |
|---|---|
| `P033` | the stop matches no line: no line starts at that number, or no line has that key. The hint lists the keys of the flow. |
| `P034` | the stop is a line the engine does not execute (`GO`, `RETURN`, `FAIL`, a comment, a blank line, a tag, a `FLOW:` or `SCENARIO` header) |

A stop is a control of the run, not part of the plan: it does not change the plan hash. `run.json` records it in `controls`.

A line **has run** when its outcome is committed, whether it passed, failed and was handled, or was skipped in a dry run; that is, at the point where the engine is about to decide what comes next ([03 · Deciding what is next](03-execution.md#4-deciding-what-is-next)). A stop pauses the run at exactly that point. Resume finishes deciding the committed line, which [03 · Resume](03-execution.md#7-resume) already does for a run that stopped after a commit.

## `skein run --to <stop>`

The run goes on as usual until the stop line has run for the first time, in any frame and any pass of an outline. Then the engine:

1. waits for async watchers, as before a pause;
2. appends `run.paused` with `stop: {"line": <n>, "key": "<key or null>", "by": "to"}` and no `waiting`;
3. writes `run.json` with status `paused`, `exit_status: 3` and `stopped` (line, key, by) instead of `waiting`;
4. prints `stopped after line <n> [<key>]; continue: skein resume <run-id>` and exits 3.

If the run ends before the stop line runs (another branch was taken, or the run failed), the run ends as usual and the console adds `line <n> did not run`.

`skein resume <run-id>` continues a stopped run like a paused one. The old stop is not applied again. `skein resume <run-id> --to <stop>` sets a new stop for the rest of the run.

`--to` with `--all` is an error (exit 2): a stop belongs to one flow.

**With parallel branches** ([20](20-language.md#parallel-scenarios)), the first branch on which the line has run stops the run. From then on no line and no branch starts. The jobs that run then finish and are committed, and the run pauses. `stop` has `"branch": "<id>"` when the line ran on a branch. `resume` continues every branch where it was.

## `skein run --pause`

`--pause` stops after every line that runs, with `by: "pause"` in `stop`. Inside an outline, it stops only during the first pass of each `RUN` line; the other passes run without stopping, and the stop after the `RUN` line itself reports the number of passes and failed passes.

With parallel branches the run stops after each line of any branch, and the summary of the line names it: `line 8 [kind] in branch 2:1 passed in 1.4 s`. Jobs of other branches finish before the prompt; their lines have a stop of their own after it.

What happens at each stop depends on the terminal:

- **stdin and stdout are a terminal.** The CLI does not exit. Below the row of the line that ended it asks:

  ```text
  ok       line 8  the ticket is classified                                  1.4 s
  …
  [Enter] next line · c continue to the end · s show the line · q quit (resume later)
  ```

  Enter resumes the run in the same process with `--pause` still on; `c` resumes without it; `s` prints `skein show <run> <line>` and asks again; `q` leaves the run paused and exits 3. End of input (Ctrl-D) is `q`. Ctrl-C at the prompt is `q`.
- **Otherwise** (CI, an agent, a pipe), `--pause` acts like `--to` the first line that runs: the run exits 3 after one line. `skein resume <run-id> --pause` runs one more line and exits 3 again.

`--pause` and `--to` together: the run stops after every line, and at the stop line `c` (or a run without a terminal) behaves like any other line. `--pause` with `--all` is an error (exit 2).

## `skein rerun <run> --from <stop>`

`rerun` makes a **new run** that reuses an old run up to the first time the stop line started, then runs the flow from that line. The old run is not changed. `<run>` is a run id or `last`.

```console
skein rerun 20261212-101502-a3f1 --from 14 [--to <stop>] [--pause] [--no-cache] [--env .env] [--wait block|exit]
```

How it works:

1. The old run must be finished (passed, failed or skipped) or paused, and not locked. Otherwise exit 2: "run <id> is running" or "is locked".
2. The CLI replans the flow **as it is now**, with the inputs of the old run's `run.started` record (inputs cannot be changed: a new input means a new run). Plan problems exit 2.
3. The **cut** is the journal record that starts the first execution of the stop line. If the stop line never started in the old run, exit 2: "line <n> did not run in <id>". The `START` line cannot be the stop of a rerun (exit 2, "start a new run"): nothing before it could be reused.
4. Every line that started before the cut must be in the new plan **at the same line number with the same line hash** (below). If one is not, exit 2 with problem `P035`, naming the first such line (the `RUN` line of an outline also stands for its `PER` line, except `IN PARALLEL`): "line <n> changed since run <id>; start a new run". There is no `--force`: an old result reused for a changed line would be wrong.
5. The new run's folder gets:
   - the journal records before the cut. Their job ids name the new run. `run.started` carries the new plan's hash, so a later `skein resume` of the new run compares with the plan it runs. It also carries the time the rerun began, so the new run's duration is its own. The other copied records keep their times;
   - the `context/` snapshots those records refer to (each with the new run's `run_id`);
   - the `steps/<NNNN>-*/` folders of the executions before the cut, copied (a hard link where the store allows it).

   `driver-state/` is not copied: drivers rebuild what they keep there.
6. The new run's `run.json` has `rerun_of: {"run": "<old id>", "from": {"line": <n>, "key": "<key or null>"}}`, and `run.resumed` is the first record after the copied ones.
7. The engine then continues the new run exactly as `resume` does ([03 · Resume](03-execution.md#7-resume)). The console prints `line <n>: kept from run <old id>` for the line before the cut, which is decided, not run again. The engine rebuilds the frame stack and the context from the copied records and starts the cut line. Lines from the cut on may differ from the old run: the plan is the new one.

The **line hash** is a hash of the line's keyword, its text (with continuation lines), its step id and its bindings; for a line with an `OTHERWISE` also of that sentence, its step and its bindings. `plan.json` stores it for every line (`line_hash`), and `skein plan` does not print it. A plan hash still covers the whole plan.

A line after the cut that has [`ONCE`](20-language.md#once-do-a-thing-once-over-all-runs) and a value is not done again when the old run did it: it gives the outputs of its record. `skein once forget` removes the record first when it should be done again. A cut inside a call of a scenario with `ONCE` under its title does the lines after the cut again, because the start of the call is before the cut; the end of the call writes the record anew.

A cut inside a called scenario or an outline pass is fine: the copied records hold the `call` records, so resume rebuilds those frames. In an outline, the first execution of a line is in pass 1, so the whole outline runs again from that line of pass 1.

A line that ran in a parallel scenario or in a pass of an outline with `IN PARALLEL` cannot be the cut yet: "rerun --from a line inside a parallel scenario is not supported yet; rerun from the RUN line" (exit 2). A cut below such a `RUN` line is fine. A parallel scenario that had not ended at the cut keeps the lines it had and goes on.

## A run in parts: `skein part`

A CI that runs a flow in several jobs runs one command in each job. A part goes on from the run of the job before it, so no line runs twice. This needs what the job before left: without a remote store, a repeated job starts from the older `.runs` and runs its lines again.

| Command | What it does |
|---|---|
| `skein part start <flow> [--to <stop>] [--input k=v]` | starts a run, as `skein run` |
| `skein part next <run> [--to <stop>]` | goes on, as `skein resume`; without `--to`, to the end of the flow |
| `skein part end <run>` | runs nothing; its exit status is that of the whole run |

All take `--env` and `--root`, and `<run>` can be `last`. A `WAIT` line waits inside the job of its part.

**The answer.** When the standard output is no terminal, as in a job of a CI, or with `--json`, its last line is one JSON object. In a terminal the result stands in words. The JSON object:

```json
{"run": "20261225-101502-a3f1", "state": "paused", "exit": 0, "stopped": 4}
```

`state` is `paused`, `passed`, `problems`, `failed` or `skipped`. `exit` is the exit status that the run ended with: 0 while it is paused, 5 for `problems`. `stopped` is the line of the stop, or null. The text of a paused part says `Run paused`, without an exit status. The command checks first that the files below can be written; a file that fails later is an error (exit 2), and the JSON is still printed. Without a run id, no `SKEIN_RUN=` is written. With the variable `GITHUB_OUTPUT` set, `run=`, `state=` and `exit=` are added to that file. `--dotenv <file>` writes `SKEIN_RUN=`, `SKEIN_STATE=` and `SKEIN_EXIT=` into it.

**Exit status.** `start` and `next` end with 0 when the run is paused, has passed, was skipped or has problems, and with the status of the run when it failed. `end` ends with the status of the run, so 5 for problems.

- `next` on a run that is over does nothing and says so. When the run failed, it ends with the status of the run, so a job that is repeated stays red. Otherwise it ends with 0.
- `next` on a run whose part died in the middle goes on as `skein resume` does.
- A run that stands at the stop of `next --to` or past it, such as when a platform repeats a job, does nothing: state `paused`, exit 0. The run has reached the stop when it paused there, or the line ended well and a later line of its scenario has started. A run that a failure is ending goes on to its end. A person who runs `skein resume --to` with such a stop goes on to the end.
- A failure that no line takes (no `ON [failed]`, no `OTHERWISE`) ends the run in the same part, after its `ON the run has [failed]` handler. So the job that failed is the one that is red. When the flow goes on, the run pauses at its stop as usual.
- A step that no longer takes or gives what it did when the run started is `R003` ([03](03-execution.md#7-resume)).
- `end` of a run that is not over is an error (exit 2). It names the command that goes on.

**What a job needs.** With a folder store, the folder `.runs` of the job before. With a remote store (`[store] url`), nothing. The project can be at another path ([16](16-placement.md)).

### The parts of a flow

`skein part list <flow> [--json]` and `Skein.parts(flow)` give the parts in order. They run nothing. A part is one line of the root of the flow. A flow with one line is one part.

| Field | What it is |
|---|---|
| `key`, `line` | the key and the number of the stop line |
| `to` | what `--to` takes for it. The job of the last part takes no `--to` |
| `title` | the sentences of its lines |
| `requires` | the tags of every line that can run in the job: of the calls, the routes and the jumps back too |
| `secrets` | the variables that hold the secrets of those lines, of the run store and of the tracer |
| `needs_store` | a line has `ONCE` or reads `{last.…}`: its records must outlive the pipeline, so the project needs a remote store |

**One job.** `whole` has the reasons why the flow cannot be split: a `SERVE` or a `WATCH` in the `BACKGROUND` runs for the whole run. The flow then has one part.

**Lines in one job.** What a job leaves on its machine, such as a file in `/tmp`, is gone in the next one. The engine cannot see this. Join such lines in `skein.toml`:

```toml
[ci]
together = [["build", "test"]]   # line keys of neighbouring lines
```

A group counts only for a flow that has all its names. A name that no flow has, names that no flow has all of, or lines that are neighbours in no flow, are a problem (`C002`), in `skein check` too. A flow given by its path outside `flows/` counts. When the lines are neighbours in one flow and not in another, the group holds in the first; `skein part list` of the other says so, and `apart` of `Parts` has the same line.

## `skein show [<run>] [<stop>]`

`show` reads the run store only: it runs nothing and takes no lock. `<run>` is a run id or `last` (the newest run in the run store, by id); without it, `last`. `--json` prints the same data as JSON.

In a terminal, `show` has the look of a run ([11](11-config-cli-api.md#the-look-of-the-output)): a row for each line with its state first, `waiting` for the line at which a paused run waits, and below them how the run ended and how to go on. What is below here is the output that a program reads; it has the same facts.

Without a stop, `show` prints the run:

```text
run 20261212-101502-a3f1 · flows/triage.skein · failed (exit 1) · 41.2 s
inputs: tickets · rerun of 20261212-094400-77c2 from line 14 · stopped after line 8 [kind]

  #   line  key            step       status   tries  time    outputs
  1   4     docs           list_files passed   1      0.1 s   files: 774 files
  2   6     triage         RUN        failed   -      40.9 s  5 passes, 1 failed
  3   8     triage.kind    classify   passed   1      1.4 s   label: "bug"
  …
```

When a line called a driver, the table also has the columns `calls`, `errors` (by kind), `retries` and `tokens`, and a line `driver calls: …` with the totals of all passes; the `RUN` row has the sum of everything it ran. A line that passed although a call failed is `passed (with driver errors)` ([08](08-drivers.md#call-records)). With `--json` these are `usage`, `driver_errors` and `dropped` of each execution, and `totals`.

One row per execution, in order; inside an outline, the rows of pass 1 only, and the `RUN` row counts the passes. Status is one of `passed`, `failed`, `skipped` (dry run), `cached` (from the result cache), `once` (a record of `ONCE` says it was done before), `fallback (<reason>)` (a safe value instead of an answer, [05](05-steps.md#results-and-codes)), `running`, or `kept` in a rerun for an execution copied from the old run (the line view says `kept from run <old id>`; `--json` keeps the execution's own status and adds `kept_from`). Each output value is cut at 60 characters; a `File` shows its path; `Rows` shows its count.

A line that failed and whose [`OTHERWISE`](20-language.md#otherwise-what-is-done-instead) settled it is `otherwise (line: standard_answer after timeout)`, or `skipped (line: …)` when the step said that nothing has to be done: what took the failure, the step that ran instead, and the reason of the first failure. The tries are those of the line; the outputs are those of the step. In place of `line` stands `run line` or `scenario` when the `OTHERWISE` of a call took the failure. The row of an outline has the count of its settled passes. When the step failed too, the line is `failed`. With a stop, `show` prints the failure of the line, the step and its attempts after those of the line. In `--json` an execution has `otherwise` (`step`, `level`, `status`, `reason` and `message` of the first failure, `why` it was skipped or failed too, `execution`, `attempts`), null for any other line. When two ran for one line, `otherwise` is the last one and `otherwise_before` has those before it. The run has the list [`settled`](11-config-cli-api.md#settled-failures).

Below the row of a line that failed, `log file: <path>` names the `step.log` of its last try; with a stop it stands after the attempts. A terminal shows the path from the folder you are in and never cuts it. With `--json` it is the field `log` of the execution. When the run is in a remote store and the file is not here, the line says `log file is not here, get it from: <address>`, and `--json` has `log_in_store`. An address is given only for a file that the store has. When the store does not answer, the line says that it may be there, and the field is `log_maybe_in_store`.

When the run has parallel branches ([03](03-execution.md#branches)), the rows stand under their branch. Its heading says when the branch started and ended, its status, how many lines ran in it and what their driver calls used, the branches it started included:

```text
branch 2 · Index docs (line 2 of root) · 10:15:02.1 to 10:15:14.9 · done in 12.8 s · 3 lines
```

A pass of an outline with `IN PARALLEL` is a branch, so pass 1 has a heading. `--json` has the field `branch` in each execution, and the list `branches` with every branch, also of the other passes: `id`, `caller` (the branch that started it), `line`, `scenario`, `pass`, `status`, `started`, `ended`, `seconds`, `lines`, `usage`, `span_id` and `parent_span_id`.

With a stop, `show` prints everything about that line. For each execution of it (every pass, with its pass number and item; `--pass <n>` picks one) it prints:

- the step (a project step as its file and name, `steps/s.py:double`; a package step by its id; `--json` has the full `step_id` of every execution) and bindings;
- every attempt (time, code, reason, message);
- the outputs in full (pretty JSON, each value cut at 64 KiB with a note);
- the files with their sizes and paths;
- the last 40 lines of each attempt's `step.log` (`--log` prints all of it).

Secrets are already masked in the run store.

`skein resume` also accepts `last`.

## Command packages: `skein.commands`

A package adds a command to `skein` by registering an object in the entry point group `skein.commands`. The entry point's name is the command's name.

```toml
[project.entry-points."skein.commands"]
init = "skein_tools.init:command"
```

The object follows the protocol `skein.sdk.Command`:

```python
class Command(Protocol):
    help: str                                          # one line, shown by skein --help
    def arguments(self, parser: argparse.ArgumentParser) -> None: ...
    def run(self, args: argparse.Namespace) -> int: ...   # the exit status
```

The CLI loads every entry point of the group when it starts, adds a subcommand per command and calls `run` with the parsed arguments. `run` gets no `Skein` object: a command may run outside a project (`init`), and builds `Skein(...)` itself when it needs one. Rules:

- A command never replaces a built-in command. A name that is a built-in, or that two packages register, is not added; the CLI prints one warning per name on stderr (`skein: command "<name>" of <distribution> is not added: <reason>`) and goes on.
- A command writes through `skein.look`, so that it looks like the other commands and `--color` holds for it ([11 · The look of the output](11-config-cli-api.md#the-look-of-the-output)).
- A command whose entry point fails to load is not added; the warning names the error. The other commands still work.
- The exit statuses of [11 · Exit statuses](11-config-cli-api.md#exit-statuses) apply; an exception that escapes `run` is exit 4 with the traceback on stderr, and a failure in three lines after it.

## Problem codes

| Code | Meaning |
|---|---|
| `P033` | a stop matches no line |
| `P034` | a stop names a line the engine does not execute |
| `P035` | `rerun --from`: a line before the cut changed since the old run |
