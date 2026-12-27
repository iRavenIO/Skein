# unit/engine

The run engine: the controller, stops and pauses, resume, replay, handlers, loop caps and events. The package under test is [src/skein/engine](../../../src/skein/engine/README.md).

| File | What it tests |
|---|---|
| `test_controller.py` | A run of three lines leaves the documented folder. A failed line ends the run. An exception fails its line. An invalid plan creates no run folder. |
| `test_controls.py` | The stop check of the run loop: stop values, a stop that matches its line once, and pauses at the right lines. |
| `test_decide.py` | The decide step: each operator, boolean outputs and code names, and problems found at plan time. |
| `test_dry_file_outputs.py` | A `File` output in a dry run: the step hash accepts it, and a dry run commits a reference to it. |
| `test_dry_run.py` | A dry run: a step with outputs and no dry outputs is a plan problem. Read-only steps run, and the other steps use their dry outputs. |
| `test_each_sources.py` | Outline sources for lists, rows and bytes: slices and chunks with the right bounds, records for resume, and building a source from a value. |
| `test_events.py` | Gates and events: gates run in background order, a veto fails the line, and a gate sees the metrics of failed attempts. |
| `test_frames.py` | Called frames: a jump inside a called frame returns to the caller. Each pass of an outline runs on its own branch and commits once. |
| `test_handlers.py` | Handlers: a local handler recovers from a failure. The global handler runs once and fails the run. |
| `test_loop_caps.py` | Loop caps: jumps count against the cap, the next match fails when the cap is reached, and counters are kept per frame. |
| `test_pause.py` | Pause: a wait that is not done pauses the run, and a resume that is not done pauses again. |
| `test_record_order.py` | The records of a run come in the order of 0.4.0. The test reads `tests/data/order-0.4.0.json`. |
| `test_replay.py` | Replay: every prefix of the journals of finished runs gives a consistent state, and a full replay rebuilds the root context. It uses the flow files in `tests/features/projects`. |
| `test_results_cap.py` | The JSON size of outline results, counted pass by pass. |
| `test_resume.py` | Resume after an interruption: one test for each row of the table in docs/03 section 7. |
| `test_runtime.py` | One task: it resolves its job and commits, and a failed task commits nothing. |

## Test

```console
uv run pytest tests/unit/engine -q
```
