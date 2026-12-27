# unit/env

Settings and configuration: resolution from the shell, files and defaults, masking of secret values, and the `dict` setting type. The package under test is [src/skein/env](../../../src/skein/env/README.md).

| File | What it tests |
|---|---|
| `test_config.py` | The documented configuration keys, the defaults, the folder source, and problems that are collected without a stop. |
| `test_config_unknown_keys.py` | A key of `skein.toml` that no code reads is a problem. |
| `test_config_v080.py` | `[store]` and `[executors]` of 0.8.0: schemes and their packages, `store` and `project` and the pairs that cannot work, the table `secrets`. |
| `test_dict_setting.py` | A `dict[str, Any]` setting: its default, file and environment values, the rejection of a value that is no JSON object, and its type name. |
| `test_masking.py` | Masking of secret values: the value and its base64 and URL forms are hidden, short values are kept, and JSON masking reports what it changed. |
| `test_resolve.py` | The order of resolution: shell, then file, then defaults. The format of env files, and bad lines and missing files. |
| `test_settings.py` | Resolving settings: the names of environment variables, the file addresses, and the resolution chart. |

## Test

```console
uv run pytest tests/unit/env -q
```
