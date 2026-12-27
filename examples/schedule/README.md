# Schedule example

A flow that says when it wants to start, and that handles only what is new since its last good run.

## Contents

| Name | What it is |
|---|---|
| `skein.toml` | The time zone of the schedule, and the file with the orders in `[config]`. |
| `flows/` | [One flow](flows/README.md): `new-orders.skein`. |
| `steps/` | [Two steps](steps/README.md). |
| `data/` | `orders.csv`: two old orders, and one with a time far ahead, so that every run finds one. |

## Use

From this folder, with the repository environment (`uv sync` at the root):

```console
uv run skein run flows/new-orders.skein
```

```text
$ skein run flows/new-orders.skein
flows/new-orders.skein  3 lines

ok       line  5  START every day at 07:30                                 0.3 s
ok       line  8  the orders of {config.orders} since {last.started}       0.2 s
ok       line 10  a report on {new.orders} is written                      0.2 s

passed   3 lines in 0.7 s
         returned report: steps/0003-report/files/report.md
         returned count: 1
         see it with: skein show 20261224-202036-add1
```

A run by hand works at any time: `START every day at 07:30` starts nothing by itself. Skein has no clock. A trigger writer makes the file for a system that has one. This prints the text for cron:

```console
uv run python -c "from skein import Skein; [print(text) for text in Skein('.').triggers(['crontab']).values()]"
```

It only prints. Read the text, and put the line into your crontab yourself.

`{last.started}` is the start of the newest run that passed. The first run takes one day before now. [docs/09](../../docs/09-data-and-context.md#the-last-run) has the rules.

## Trigger files

The command `skein trigger init` of [skein-tools](https://github.com/iRavenIO/skein-tools) writes the files of the installed trigger writers.

## Test

```console
uv run pytest tests/features/test_v090_examples.py -q
```
