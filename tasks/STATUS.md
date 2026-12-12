# Status

Tick a task only when its "Done when" commands and `make check` pass. One commit per task.

## Stage 0 · Setup

- [x] T0.1 · Repository skeleton
- [x] T0.2 · Tooling and `make check`
- [x] T0.3 · Package tree and the import contract
- [x] T0.4 · Continuous integration

## Stage 1 · Model and language

- [x] T1.1 · Feature model
- [x] T1.2 · Results, jobs, context, events, plan, protocols
- [x] T1.3 · Lexer
- [x] T1.4 · References
- [x] T1.5 · Parser
- [x] T1.6 · Golden tests for the documented features

## Stage 2 · SDK, registry, planner

- [x] T2.1 · Patterns and parameter types
- [x] T2.2 · Step base classes and decorators
- [x] T2.3 · Result helpers, driver contracts, capabilities
- [x] T2.4 · Kinds: names, keywords, plan-time checks
- [x] T2.5 · Project configuration
- [x] T2.6 · Registry
- [x] T2.7 · Planner: match and bind
- [x] T2.8 · Planner: graph and data flow
- [x] T2.9 · Planner: the remaining checks
- [x] T2.10 · API and CLI for plan, check, list
- [x] T2.11 · Sample package and planning rows 30–40, 48–50, 58

## Stage 3 · Worker, inline executor, task kind

- [x] T3.1 · Storage: layout, journal, snapshots
- [x] T3.2 · Worker
- [x] T3.3 · Inline executor
- [x] T3.4 · Runtime and the task kind, one attempt
- [x] T3.5 · Controller for straight-line scenarios
- [x] T3.6 · `skein.testing`
- [x] T3.7 · Rows 11, 23, 43, 52

## Stage 4 · Control flow

- [x] T4.1 · Frames and actions
- [x] T4.2 · Routes and `Go to`
- [x] T4.3 · `Run` and `Return`
- [x] T4.4 · `Each`, branches, `Keep going`
- [x] T4.5 · Loop caps
- [x] T4.6 · Rows 2–10

## Stage 5 · Failure

- [x] T5.1 · The attempt loop
- [x] T5.2 · Hook jobs
- [x] T5.3 · Handlers and `Fail with`
- [x] T5.4 · Rows 13–15, 18–20, 22, 51, 57

## Stage 6 · Local executor and CLI

- [x] T6.1 · Environment and masking
- [x] T6.2 · Worker entry point and the local executor
- [x] T6.3 · Logs and the console
- [x] T6.4 · `skein run` and exit statuses
- [x] T6.5 · Rows 16, 17, 41, 42, 44, 45, 59

## Stage 7 · When, Watch, Wait

- [x] T7.1 · The start kind
- [x] T7.2 · Events, metrics, the watch kind
- [x] T7.3 · The wait kind, block mode
- [x] T7.4 · Pause: exit mode
- [x] T7.5 · Rows 1, 12, 21, 24–26, 53, 54

## Stage 8 · Resume, dry run, catalog

- [x] T8.1 · Journal replay
- [x] T8.2 · `skein resume`
- [x] T8.3 · Dry run
- [x] T8.4 · Catalog, describe, lock, runs, step
- [x] T8.5 · Rows 27–29, 46, 47, 55, 56

## Stage 9 · Finish

- [x] T9.1 · The whole matrix
- [x] T9.2 · Docs in sync
- [x] T9.3 · Quickstart that works
- [x] T9.4 · Version 0.1.0

## Stage 10 · Version 0.1.1: fixes

- [x] T10.1 · Public lock file and tooling
- [x] T10.2 · Masking values, not text
- [x] T10.3 · Run lock and resume order
- [x] T10.4 · Unknown names and wrong bindings are plan problems
- [x] T10.5 · Loop caps
- [x] T10.6 · Lexer and parser
- [x] T10.7 · Watchers never fail a line they did not veto
- [x] T10.8 · References are checked at plan time
- [x] T10.9 · Wait
- [x] T10.10 · Smaller engine gaps
- [x] T10.11 · Tests that prove what they claim
- [x] T10.12 · Docs and handover
- [x] T10.13 · Version 0.1.1

## Stage 11 · Version 0.1.2: `Each` over large sources

- [x] T11.1 · `Rows`, `Slice`, `Chunk`
- [x] T11.2 · The language and the planner
- [x] T11.3 · `EachSource` in the engine
- [x] T11.4 · Snapshots of byte sources
- [x] T11.5 · Resume
- [x] T11.6 · The cap on `results`
- [x] T11.7 · Docs, version 0.1.2

## Stage 12 · Version 0.2.0: settings and services

- [x] T12.1 · The settings schema
- [x] T12.2 · Resolving settings
- [x] T12.3 · Settings in planning and in the job
- [x] T12.4 · Services on drivers
- [x] T12.5 · `StepLog` and `step.jsonl`
- [x] T12.6 · The run log and the log service settings
- [x] T12.7 · CLI, catalog and testing helpers
- [x] T12.8 · The interface number
- [x] T12.9 · `skein lint`
- [x] T12.10 · `skein docs`: wiki pages
- [x] T12.11 · Docs in sync
- [x] T12.12 · Version 0.2.0

## Stage 13 · Version 0.2.1: the language of 0.2.1

- [x] T13.1 · Reading list files in the core
- [x] T13.2 · The lexer
- [x] T13.3 · The feature model
- [x] T13.4 · The parser
- [x] T13.5 · Kinds, step classes and matching
- [x] T13.6 · Migrate every feature and test
- [x] T13.7 · Scopes, keys and references in the planner
- [x] T13.8 · The engine: the root, keys, conditions and outlines
- [x] T13.9 · Indexing and row fields
- [x] T13.10 · `SAMPLE` and `--sample`
- [x] T13.11 · Data tables
- [x] T13.12 · Validation rules
- [x] T13.13 · The result cache
- [x] T13.14 · Docs in sync
- [x] T13.15 · Version 0.2.1

## Stage 14 · Version 0.3.0: run controls and command packages

- [x] T14.1 · Stops and line hashes in the planner
- [x] T14.2 · `--to`: stop after a line
- [x] T14.3 · `--pause`: one line at a time
- [x] T14.4 · `rerun --from`
- [x] T14.5 · `show`
- [x] T14.6 · Command packages: `skein.commands`
- [ ] T14.7 · Docs in sync, version 0.3.0
