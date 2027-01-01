# unit/planner

The planner: checks a flow before a run, and builds the graph, the scopes, the stops and the lock file. The package under test is [src/skein/planner](../../../src/skein/planner/README.md).

| File | What it tests |
|---|---|
| `helpers.py` | Helper that builds a graph and a plan from flow text, with one step per line. It is not a test. |
| `test_after.py` | `IN PARALLEL` and `AFTER` at the end of a scenario: a valid flow has no problem, and the problem codes P040 to P042 are reported. |
| `test_checks.py` | Plan checks: unique and reserved names, required and missing inputs, and a jump that needs a cap. |
| `test_graph_dataflow.py` | The graph of a plan: edges for jumps, routes, handlers and the global handler, values shared by a call, and outline passes that hide their commits. |
| `test_lock.py` | The lock file: it records the step of every line, and a changed step or pattern is reported. |
| `test_match_bind.py` | Matching lines to step bindings: the first matching source wins, a source that does not match does not hide a later one, and ambiguous matches. |
| `test_match_packages.py` | One sentence in two step packages: `WITH`, the longer sentence, else `P052`. |
| `test_needs.py` | `NEEDS`: what a call gives, and what the scenario may read. |
| `test_otherwise.py` | `OTHERWISE` in the plan. |
| `test_outline_sources.py` | The `PER` line of an outline against its source: a sub-line that fits or does not fit the source, and slice and chunk parameters. |
| `test_problem_codes.py` | One planner test for each problem code that only has tests in other layers, such as P025 and P037. |
| `test_reach.py` | Reachability: a straight root, routes, calls and handler counts, and a stop before a route that cuts it. |
| `test_reference_values.py` | References to config, inputs and nested paths are checked at plan time, including optional config. |
| `test_requires.py` | `REQUIRES`: the tags of a line, and where each comes from. |
| `test_scope_at.py` | The scope at a line: inside an outline, a line does not see itself or later lines, and the scope after an outline. |
| `test_scopes.py` | Scopes and keys: names in the root scope, prefixed names elsewhere, and the reading order of references. |
| `test_serve.py` | The services of a flow: `SERVE`, `WITH` with a service, its contract and its place. |
| `test_uses.py` | The host of a bound value for `skein uses`: written, a setting, built. |
| `test_stops.py` | Stops and line hashes: a line number names the line at that place, start and run lines are stops, and continuation lines are handled. |
| `test_unknown_names.py` | Scenario names used as targets must exist: routes, failure targets and background targets. `With` must name a fitting binding. |
| `test_with_using.py` | A `WITH` line with several bindings, read by the `using` sentence of the step. |
| `test_with_v070.py` | `WITH` with a binding: the driver that gets it is found by its contract. |

## Test

```console
uv run pytest tests/unit/planner -q
```
