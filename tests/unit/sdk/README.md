# unit/sdk

The public SDK that step authors use: drivers, steps, settings, rules, patterns, retries, sources and loading. The package under test is [src/skein/sdk](../../../src/skein/sdk/README.md).

| File | What it tests |
|---|---|
| `test_driver.py` | Driver classes: the contract is taken from the implementations, different flags are an import error, and store round trips. |
| `test_driver_error.py` | `DriverError`: its kind and retryable flag, retryable as the second argument, and an unknown kind. |
| `test_fake_collections.py` | A fake builds a dataclass wherever the declared return type holds one: alone, in a list, in a dict, as an optional or nested. |
| `test_file.py` | The `File` value: reading a file. |
| `test_folder_value.py` | The folder value: it lists its files, survives JSON, and rejects a path that is no folder. |
| `test_loading.py` | Loading a step file under the module name of its folder, loading only the named file, and reporting a broken file. |
| `test_once_key.py` | `once`: the natural key of what a step does. |
| `test_otherwise.py` | `@otherwise`, `Otherwise` and `Skip`, and what lint, the catalog and the pages say of the kind. |
| `test_patterns.py` | Parameter patterns: parameter definitions, lazy parsing that tries later splits for typed parameters, and untyped parameters. |
| `test_precheck.py` | The precheck: the real driver and the fake are checked before they run or answer. |
| `test_r009.py` | Rule R009: a step file may import another step file, a helper module is allowed, and a file that does not parse gets its own error. |
| `test_retry.py` | Retry waits: the wait starts at one second and doubles, it is random up to the backoff, and it is capped. |
| `test_routes.py` | Route conditions against the result of a step. |
| `test_rules.py` | Validation rules: each rule passes and breaks, `min` and `max` on numbers and other values, empty values, and type names. |
| `test_settings.py` | Settings: each allowed type, required, optional and default settings, and secret settings. |
| `test_source_loading.py` | A step runs the code that is in its file, whatever a `.pyc` of it says. |
| `test_sources.py` | Source plugins and the URIs of a run: a plugin is a source, a URI is asked for at the start and at the end, and the problems it can raise. |
| `test_step.py` | The step decorator and the step class: both definitions agree, the defaults, and the wait class with begin and hooks. |
| `test_step_description.py` | The step description is its first paragraph. A first sentence over two lines is kept whole. |
| `test_tracers.py` | Tracers: the tracer `file`, the contract suite, and a tracer that cannot be loaded. |
| `test_triggers.py` | Trigger writers: `crontab`, the contract suite, and the files that `Skein.triggers` gives. It compares texts and installs nothing. |
| `test_trigger_secrets.py` | The names of the secrets of a flow in `StartLine.secrets`: of steps, bindings, services, project settings, the store, the tracer and sources. |
| `test_using.py` | `using`: the sentence that says which driver of a step gets which binding. |
| `test_values.py` | Rows, Slice and Chunk: they are exported from `skein`, and rows and slices survive JSON. |

## Test

```console
uv run pytest tests/unit/sdk -q
```
