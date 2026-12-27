# Remote store example

A run whose files are in a store and not in a folder, with one line on a machine that shares nothing with the engine. It needs no network: the store is in the memory of the process, and the other machine is a process with a folder of its own.

## Contents

| Name | What it is |
|---|---|
| `skein.toml` | The store `memory://example`, and two executor instances: `near` beside the engine, `far` elsewhere. |
| `flows/` | [One flow](flows/README.md): `count-words.skein`. |
| `steps/` | [Three steps](steps/README.md). |
| `data/` | The input: `poem.txt`. |

## Use

From this folder, with the repository environment (`uv sync` at the root):

```console
uv run skein plan flows/count-words.skein --input text=data/poem.txt
uv run skein run flows/count-words.skein --input text=data/poem.txt
uv run skein run flows/count-words.skein --input text=data/poem.txt --on far --wait
uv run skein show last
```

```text
$ skein run flows/count-words.skein --input text=data/poem.txt
flows/count-words.skein  3 lines

ok       line  3  find the longest line of {input.text}                    0.4 s
ok       line  8  count the words of {input.text}                          0.7 s
ok       line 12  write a report on {words.count} words                    0.3 s
                  and {longest.line}

passed   3 lines in 1.5 s
         returned report: steps/0003-report/files/report.md
         see it with: skein show 20261224-202033-376f
```

`plan` names the executor of each line and the input file that goes into the store. The first `run` has its engine here. The second one starts the engine itself on `far`, and the line without tags runs there too. `--wait` follows it: without it the process would end, and its memory is the store.

## With a real store

Put the address of a store that the machines can reach into `[store] url`, and an executor of a package, such as `docker` or `kubernetes`, in place of `remote-test`. The flow and the steps stay as they are. Then `skein run --on far` returns at once, and `skein runs`, `skein show`, `skein resume` and `skein export` work from any computer that has the project. [docs/16](../../docs/16-placement.md) has the rules.

## Test

```console
uv run pytest tests/features/test_v082_example.py -q
```

## Limit

`memory://` ends with the process, so `skein show` in a new process reads the local copy in `.runs/`, and `skein export` cannot fetch the files of the run on `far`.
