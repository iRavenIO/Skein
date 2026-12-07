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
- [ ] T2.7 · Planner: match and bind
- [ ] T2.8 · Planner: graph and data flow
- [ ] T2.9 · Planner: the remaining checks
- [ ] T2.10 · API and CLI for plan, check, list
- [ ] T2.11 · Sample package and planning rows 30–40, 48–50, 58

## Stage 3 · Worker, inline executor, task kind

- [ ] T3.1 · Storage: layout, journal, snapshots
- [ ] T3.2 · Worker
- [ ] T3.3 · Inline executor
- [ ] T3.4 · Runtime and the task kind, one attempt
- [ ] T3.5 · Controller for straight-line scenarios
- [ ] T3.6 · `skein.testing`
- [ ] T3.7 · Rows 11, 23, 43, 52

## Stage 4 · Control flow

- [ ] T4.1 · Frames and actions
- [ ] T4.2 · Routes and `Go to`
- [ ] T4.3 · `Run` and `Return`
- [ ] T4.4 · `Each`, branches, `Keep going`
- [ ] T4.5 · Loop caps
- [ ] T4.6 · Rows 2–10

## Stage 5 · Failure

- [ ] T5.1 · The attempt loop
- [ ] T5.2 · Hook jobs
- [ ] T5.3 · Handlers and `Fail with`
- [ ] T5.4 · Rows 13–15, 18–20, 22, 51, 57

## Stage 6 · Local executor and CLI

- [ ] T6.1 · Environment and masking
- [ ] T6.2 · Worker entry point and the local executor
- [ ] T6.3 · Logs and the console
- [ ] T6.4 · `skein run` and exit statuses
- [ ] T6.5 · Rows 16, 17, 41, 42, 44, 45, 59

## Stage 7 · When, Watch, Wait

- [ ] T7.1 · The start kind
- [ ] T7.2 · Events, metrics, the watch kind
- [ ] T7.3 · The wait kind, block mode
- [ ] T7.4 · Pause: exit mode
- [ ] T7.5 · Rows 1, 12, 21, 24–26, 53, 54

## Stage 8 · Resume, dry run, catalog

- [ ] T8.1 · Journal replay
- [ ] T8.2 · `skein resume`
- [ ] T8.3 · Dry run
- [ ] T8.4 · Catalog, describe, lock, runs, step
- [ ] T8.5 · Rows 27–29, 46, 47, 55, 56

## Stage 9 · Finish

- [ ] T9.1 · The whole matrix
- [ ] T9.2 · Docs in sync
- [ ] T9.3 · Quickstart that works
- [ ] T9.4 · Version 0.1.0
