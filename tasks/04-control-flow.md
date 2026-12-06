# Stage 4 · Control flow

Result: routes, `Go to`, `Run`, `Each`, `Return` and loop caps work. The readiness-score feature runs end to end on fakes.

Read first: [docs/03 §2 and §4](../docs/03-execution.md#2-the-run-loop), [docs/04 · Rules of the language](../docs/04-feature-language.md#rules-of-the-language), [docs/09 · Branches](../docs/09-data-and-context.md#branches).

---

### T4.1 · Frames and actions

Build in `engine/frames.py`:
- Actions as small frozen classes: `Next`, `Jump(scenario)`, `Call(scenario, line)`, `CallEach(scenario, line, items, var)`, `ReturnValue(value)`, `Handler(scenario)`, `End(failed: bool)`.
- `apply(action, state)`: the only function that changes `state.stack`.
- `end(state)`: called when the top frame has no next line; pops the frame, hands its return value to the caller's pending call, and for an `Each` call starts the next pass or finishes the line.
- Frame ids: `root`; a pass of an `Each` on line index `i` (1-based position of the line in the feature) with pass number `k` is `<parent>/<i>.<k>`. A plain `Run` keeps the caller's context object but gets its own frame on the stack.

Details:
- Every `Jump`, `Call`, return and handler writes its journal record (`jump`, `call`, `return`).
- `state.path` gets a scenario name appended whenever a frame enters a scenario (call or jump); the root context's `path` mirrors it.
- `scenario.started` is emitted on every entry.

Tests: unit tests on `apply`/`end` with hand-built states: jump inside a called frame returns to the caller; nested calls.

Done when: `uv run pytest tests/unit/engine -q`

---

### T4.2 · Routes and `Go to`

Build:
- `kinds/scenario.py` `execute` for `Go to:` → `Outcome.ok` with action `Jump`.
- `engine/decide.py`: after an ok outcome of a step line, evaluate its routes top to bottom; the first match gives `Jump`; none gives `Next`.
  - `CodeCondition`: equal to the result code, by number or by the name in the step's `codes`.
  - `OutputCondition`: compare the step's own output with the literal. `is`/`is not` compare after converting the literal to the output's type; `<`, `<=`, `>`, `>=` need numbers; `contains` works on `str` and `list`.

Details:
- The planner already rejects routes that name unknown codes or outputs (add that check to `planner/checks.py` if it is missing).

Tests: each operator; first match wins.

Done when: `uv run pytest tests/unit/engine -q`

---

### T4.3 · `Run` and `Return`

Build in `kinds/scenario.py`: `Run "S"` → action `Call`; `Return {ref}` → resolves the reference in the frame and gives `ReturnValue`.

Details:
- A plain `Run` shares the caller's context: commits made in S are visible after the line. The `Run` line itself commits nothing unless S returned a value; then it commits `{value: ...}` under the line's reference name.
- When the scenario ends without `Return`, the frame's value is `None`.

Tests: outputs of a called scenario are readable by the caller; return value under `As:`.

Done when: `uv run pytest tests/unit/kinds tests/unit/engine -q`

---

### T4.4 · `Each`, branches, `Keep going`

Build in `kinds/scenario.py` and `engine/frames.py`:
- `Each x in {ref} run "S"`: resolve the list; action `CallEach`. For each item in order: push a frame whose context is `caller.branch(frame_id, {x: item})`, run it to its end, collect its return value.
- When all passes are done, commit one entry under the line's reference name: `results` (list of return values in item order; `None` for a failed pass under `Keep going`) and `failed` (count). Add every pass's metrics to the caller's totals.
- Without `Keep going`, a failed pass fails the `Each` line itself (reason of the pass, message naming the item index); the remaining passes do not run.
- With `Keep going`, a failure inside a pass that is not handled inside the pass ends only that pass.

Details:
- A failure inside a pass first follows local `On fail go to:` handlers inside the pass. Only when it is unhandled does it end the pass. The global handler is **not** entered from inside a pass; the failure surfaces as the failure of the `Each` line in the caller, and from there the normal chart of docs/03 §4 applies (stage 5 wires the handlers).
- An empty list gives `results: []`, `failed: 0`.
- A resolved value that is not a list is a failure of the line with reason `error`.
- Nested `Each`: the inner branch's `each` holds both variables.

Tests: order; isolation (a pass cannot see another pass's outputs; the caller cannot see a pass's outputs); nested; empty list.

Done when: `uv run pytest tests/unit/kinds tests/unit/engine -q`

---

### T4.5 · Loop caps

Build in `engine/decide.py`: a route with a cap keeps a counter in `state.counters[(frame_id, route location)]`. Taking the route increments it. When the route matches and the counter already equals the cap, the route is **not** taken and the line's outcome becomes failed with reason `loop_cap`.

Details:
- "at most 3 times" means the jump is taken at most 3 times; the fourth match fails.
- Counters are journaled with the `jump` record so resume can rebuild them.

Tests: cap reached; counters are per frame (two passes of an `Each` each get their own).

Done when: `uv run pytest tests/unit/engine -q`

---

### T4.6 · Rows 2–10

Build in `tests/features/test_flow.py`: rows 2, 3, 4, 5, 6, 7, 8, 9, 10, each as `test_row_NN_...`, on the sample features (add small extra features under `tests/features/projects/` where the sample ones do not fit).

Details:
- Rows 6 and 9 end in a failed run; at this stage "failed → end the run" is enough. Stage 5 must keep them green.
- Row 2 needs a `Wait` line in the sample feature; until stage 7 use a copy of the feature where the approval scenario has a `Then` step instead. Replace it with the real feature in T7.5.

Done when:
```console
uv run pytest tests/features -q
make check
```
