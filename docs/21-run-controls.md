# 21 · Run controls and command packages (version 0.3.0)

This document is the record of the 0.3.0 change. It adds four ways to control and inspect a run from the command line, and one way for other packages to add commands to `skein`. The feature language, the step contract, the drivers' contract and the interface number (`0`) do not change.

| Command | What it does |
|---|---|
| `skein run <feature> --to <stop>` | runs until a line has run, then pauses the run |
| `skein run <feature> --pause` | pauses after every line; in a terminal, asks what to do next |
| `skein rerun <run> --from <stop>` | a new run that reuses an old run up to a line, and runs from that line again |
| `skein show <run> [<stop>]` | what a run did, or everything about one line of it |
| entry points `skein.commands` | other packages (such as `skein-tools`) add commands to `skein` |

Why: a person writing a feature tries it one part at a time. Before 0.3.0 the only ways were the whole run, `--sample`, `--dry-run` and `skein step` for one line alone. With a paid model behind every line, running the whole feature again after a change to its last line wastes time and money.

## Stops

A **stop** names one line of the feature. It is written in one of two ways:

| Form | Example | Means |
|---|---|---|
| a line number | `12` | the line that starts on line 12 of the feature file |
| a key | `kind`, `triage_ticket.kind` | the line whose `AS [name]` gives that key; a scenario-local name is written as in references, `<scenario_snake>.<name>` ([20 · Scopes](20-language-0.2.1.md)) |

The planner resolves a stop against the plan, before anything runs. A stop must be a line the engine executes: a step line (any keyword of a step kind, `START` included) or a `RUN` line. A continuation line (`AS`, `ON`, `PER`, …) names the line it belongs to. Problems, exit 2, nothing runs:

| Code | When |
|---|---|
| `P033` | the stop matches no line: no line starts at that number, or no line has that key. The hint lists the keys of the feature. |
| `P034` | the stop is a line the engine does not execute (`GO`, `RETURN`, `FAIL`, a comment, a blank line, a tag, a `FEATURE:` or `SCENARIO` header) |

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

`--to` with `--all` is an error (exit 2): a stop belongs to one feature.

## `skein run --pause`

`--pause` stops after every line that runs, with `by: "pause"` in `stop`. Inside an outline, it stops only during the first pass of each `RUN` line; the other passes run without stopping, and the stop after the `RUN` line itself reports the number of passes and failed passes.

What happens at each stop depends on the terminal:

- **stdin and stdout are a terminal.** The CLI does not exit. It prints the line's summary, the same as one row of `skein show` (status, time, outputs shortened), and asks:

  ```text
  line 8 [kind] passed in 1.4 s · label: "bug"
  [Enter] next line · c continue to the end · s show the line · q quit (resume later)
  ```

  Enter resumes the run in the same process with `--pause` still on; `c` resumes without it; `s` prints `skein show <run> <line>` and asks again; `q` leaves the run paused and exits 3. End of input (Ctrl-D) is `q`. Ctrl-C at the prompt is `q`.
- **Otherwise** (CI, an agent, a pipe), `--pause` acts like `--to` the first line that runs: the run exits 3 after one line. `skein resume <run-id> --pause` runs one more line and exits 3 again.

`--pause` and `--to` together: the run stops after every line, and at the stop line `c` (or a run without a terminal) behaves like any other line. `--pause` with `--all` is an error (exit 2).

## `skein rerun <run> --from <stop>`

`rerun` makes a **new run** that reuses an old run up to the first time the stop line started, then runs the feature from that line. The old run is not changed. `<run>` is a run id or `last`.

```console
skein rerun 20261212-101502-a3f1 --from 14 [--to <stop>] [--pause] [--no-cache] [--env .env] [--wait block|exit]
```

How it works:

1. The old run must be finished (passed, failed or skipped) or paused, and not locked. Otherwise exit 2: "run <id> is running" or "is locked".
2. The CLI replans the feature **as it is now**, with the inputs of the old run's `run.started` record (inputs cannot be changed: a new input means a new run). Plan problems exit 2.
3. The **cut** is the journal record that starts the first execution of the stop line. If the stop line never started in the old run, exit 2: "line <n> did not run in <id>". The `START` line cannot be the stop of a rerun (exit 2, "start a new run"): nothing before it could be reused.
4. Every line that started before the cut must be in the new plan **at the same line number with the same line hash** (below). If one is not, exit 2 with problem `P035`, naming the first such line: "line <n> changed since run <id>; start a new run". There is no `--force`: an old result reused for a changed line would be wrong.
5. The new run's folder gets: the journal records before the cut (their job ids name the new run, and `run.started` carries the new plan's hash, so a later `skein resume` of the new run compares with the plan it runs, and the time the rerun began, so the new run's duration is its own; the other copied records keep their times); the `context/` snapshots those records refer to (each with the new run's `run_id`); the `steps/<NNNN>-*/` folders of the executions before the cut, copied (a hard link where the store allows it). `driver-state/` is not copied: drivers rebuild what they keep there.
6. The new run's `run.json` has `rerun_of: {"run": "<old id>", "from": {"line": <n>, "key": "<key or null>"}}`, and `run.resumed` is the first record after the copied ones.
7. The engine then continues the new run exactly as `resume` does (the console prints `line <n>: kept from run <old id>` for the line before the cut, which is decided, not run again) ([03 · Resume](03-execution.md#7-resume)): it rebuilds the frame stack and the context from the copied records and starts the cut line. Lines from the cut on may differ from the old run: the plan is the new one.

The **line hash** is a hash of the line's keyword, its text (with continuation lines), its step id and its bindings. `plan.json` stores it for every line (`line_hash`), and `skein plan` does not print it. A plan hash still covers the whole plan.

A cut inside a called scenario or an outline pass is fine: the copied records hold the `call` records, so resume rebuilds those frames. In an outline, the first execution of a line is in pass 1, so the whole outline runs again from that line of pass 1.

## `skein show [<run>] [<stop>]`

`show` reads the run store only: it runs nothing and takes no lock. `<run>` is a run id or `last` (the newest run in the run store, by id); without it, `last`. `--json` prints the same data as JSON.

Without a stop, `show` prints the run:

```text
run 20261212-101502-a3f1 · features/triage.feature · failed (exit 1) · 41.2 s
inputs: tickets · rerun of 20261212-094400-77c2 from line 14 · stopped after line 8 [kind]

  #   line  key            step       status   tries  time    outputs
  1   4     docs           list_files passed   1      0.1 s   files: 774 files
  2   6     triage         RUN        failed   -      40.9 s  5 passes, 1 failed
  3   8     triage.kind    classify   passed   1      1.4 s   label: "bug"
  …
```

One row per execution, in order; inside an outline, the rows of pass 1 only, and the `RUN` row counts the passes. Status is one of `passed`, `failed`, `skipped` (dry run), `cached` (from the result cache), `running`, or `kept` in a rerun for an execution copied from the old run (the line view says `kept from run <old id>`; `--json` keeps the execution's own status and adds `kept_from`). Each output value is cut at 60 characters; a `File` shows its path; `Rows` shows its count.

With a stop, `show` prints everything about that line: for each execution of it (every pass, with its pass number and item; `--pass <n>` picks one), the step (a project step as its file and name, `steps/s.py:double`; a package step by its id; `--json` has the full `step_id` of every execution) and bindings, every attempt (time, code, reason, message), the outputs in full (pretty JSON, each value cut at 64 KiB with a note), the files with their sizes and paths, and the last 40 lines of each attempt's `step.log` (`--log` prints all of it). Secrets are already masked in the run store.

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
- A command whose entry point fails to load is not added; the warning names the error. The other commands still work.
- The exit statuses of [11 · Exit statuses](11-config-cli-api.md#exit-statuses) apply; an exception that escapes `run` is exit 4 with the traceback on stderr.

## Problem codes

| Code | Meaning |
|---|---|
| `P033` | a stop matches no line |
| `P034` | a stop names a line the engine does not execute |
| `P035` | `rerun --from`: a line before the cut changed since the old run |
