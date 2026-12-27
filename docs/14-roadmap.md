# 14 · Roadmap

What each version added is in the [changelog](../CHANGELOG.md). This page lists what is not built.

| Item | What |
|---|---|
| A server | runs that start from events, and waits that go on without a scheduled `skein resume` |
| Temporal, Argo Workflows and Airflow | their executor types, and compiling a `Plan`, or the part placed on one instance, to a native workflow ([16](16-placement.md#7-what-is-built)) |
| A Kubernetes executor | postponed |
| `rerun --from` inside a branch | today such a rerun starts from the `RUN` line |
| Parallel groups of lines | single lines at the same time, without a scenario for each |
| Windows | not supported |

None of these changes the flow language or the step contract.

## Where a run would go

Solid arrows are built. Dotted arrows are not.

```mermaid
flowchart LR
    P["Plan"] --> E["Engine"]
    E --> L["local and inline jobs"]
    E --> D["jobs of executor packages"]
    E -.-> T["Temporal activities"]
    P -.-> W["Argo or Airflow workflow"]
```

## Who continues a wait

Today a scheduled `skein resume --paused` continues a paused run ([03](03-execution.md)).

```mermaid
flowchart LR
    R["paused run"] --> S["your scheduler<br/>skein resume --paused"]
    R -.-> V["a Skein server"]
```
