# Service example

A flow with a server of its own: a small model that starts with the run, answers two lines and stops with the run. It needs no network and no package: the server is in `trend.py`, and its model is a straight line. The run also writes its spans to a file.

## Contents

| Name | What it is |
|---|---|
| `skein.toml` | `[services.trend]`: the class of the service, how long to wait for it, and its port. `[tracing]`: the tracer `file`. |
| `trend.py` | `TrendServer`, the service; `Trend`, the contract that it serves; `TrendClient`, the driver that talks to it. |
| `flows/` | [One flow](flows/README.md): `predict-sales.skein`. |
| `steps/` | [One step](steps/README.md). |
| `data/` | The input: `north.txt` and `south.txt`, one number for each month. |

## Use

From this folder, with the repository environment (`uv sync` at the root):

```console
uv run skein run flows/predict-sales.skein --input north=data/north.txt --input south=data/south.txt
uv run skein show last
uv run skein config services.trend
```

```text
$ skein run flows/predict-sales.skein --input north=data/north.txt --input south=data/south.txt
flows/predict-sales.skein  2 lines

         service trend: started
         service trend: ready at 127.0.0.1:18931
ok       line  7  the next 3 months after {input.north} are predicted      0.5 s
ok       line 10  the next 3 months after {input.south} are predicted      0.3 s
         service trend: stopped

passed   2 lines in 0.9 s
         returned north: [16.0, 18.0, 20.0]
         returned south: [27.0, 26.0, 25.0]
         metrics: driver_calls 2
         see it with: skein show 20261224-202037-380c
```

The spans are in `.runs/<run>/spans.jsonl`: the run, its lines, their attempts and the calls of the driver.

When another program uses port 18931, give another one: `SKEIN_SERVICES__TREND__PORT=18932 uv run skein run …`.

## With a real model

Write a class like `TrendServer` that starts your model server, or take one from a package, and name it in `use`. `requires = ["gpu"]` puts its job on an instance with that tag. The flow and the steps stay as they are. [docs/17](../../docs/17-settings-and-services.md#services-of-a-run) has the rules.

## Test

```console
uv run pytest tests/features/test_v090_examples.py -q
```
