# What a person sees of each command

The output of the commands in the new design, in terminals of 40, 80 and 120 columns. The commands run on the project of [tests/look](../README.md). What they wrote before, without a terminal, is in `tests/look/before/`.

| File | What it has |
|---|---|
| `<command>-<width>.ansi` | the screen when the command has ended, with the codes of its colours |
| `<command>-<width>.txt` | the same without colours |

Below 60 columns a row of a run has its state, its line and its time on one line, and its texts below them. In a wider terminal the times and the running text end at column 80, so the pictures of 80 and 120 columns are often the same. [tests/look/changes.md](../changes.md) says what changed and why.

## The views

The name is that of the file, without its width. The commands of `long-run` to `long-reason` run in `tests/look/project/long/`, the others in `tests/look/project/`.

| File | What the view is | The command that was typed |
|---|---|---|
| `skein` | the command alone: the first things to do | `skein` |
| `help` | the help of `skein` | `skein --help` |
| `help-run` | the help of one command | `skein run --help` |
| `arguments` | a word that is no command | `skein go` |
| `run` | a run that passed; one line ran for three names | `skein run flows/orders.skein --input file=data/orders.txt` |
| `run-now` | the same run in its middle | `skein run flows/orders.skein --input file=data/orders.txt` |
| `run-parallel` | a run with passes that may run side by side | `skein run flows/together.skein --max-parallel 1` |
| `run-failed` | a run that failed | `skein run flows/greet.skein --input name=nobody` |
| `run-otherwise` | a run in which a line failed and `OTHERWISE` settled it | `skein run flows/by-hand.skein --input name=nobody` |
| `run-waiting` | a run that waits for an answer | `skein run flows/approve.skein --input answer=none.txt --wait exit` |
| `run-pause` | a run that asks after each line; it ends where it asks | `skein run flows/orders.skein --input file=data/orders.txt --pause` |
| `run-problem` | a flow with mistakes, which does not run | `skein run broken/words.skein` |
| `resume` | a stopped run that goes on | `skein resume last` |
| `rerun` | a run again from one line; the line before it is kept | `skein rerun last --from total` |
| `show` | what a run did | `skein show` |
| `show-failed` | what a failed run did | `skein show` |
| `show-waiting` | what a run did that waits | `skein show` |
| `show-line` | all of one line of a run | `skein show last orders` |
| `runs` | the runs of the project | `skein runs` |
| `runs-none` | a project without a run | `skein runs` |
| `runs-summary` | the calls and errors of each run | `skein runs summary --flow flows/greet.skein` |
| `export` | a run whose returned file is copied | `skein export last out` |
| `plan` | the step of each line, and an input that is missing | `skein plan flows/orders.skein` |
| `check` | flows without a problem | `skein check` |
| `check-warning` | a step with a warning | `skein check --root warned` |
| `check-problem` | a flow with two problems | `skein check broken` |
| `scope` | the names that a line can use | `skein scope flows/orders.skein 14` |
| `step` | one line that runs alone | `skein step "THEN the letter to {input.name} is written" --input name=ann` |
| `list-steps` | the steps of the project | `skein list steps` |
| `list-drivers` | the drivers and their settings | `skein list drivers` |
| `describe` | one step | `skein describe letter` |
| `catalog` | every step in full | `skein catalog` |
| `config` | every setting and where it comes from | `skein config` |
| `config-probe` | what a service does for each mode | `skein config mail --probe` |
| `once-list` | the records of what is done only once | `skein once list` |
| `once-forget` | the records that would go | `skein once forget ann` |
| `cache` | the kept results are removed | `skein cache clear` |
| `lint` | a package without a problem | `skein lint ../sample` |
| `docs` | the pages of a package are written | `skein docs ../sample --out wiki` |
| `migrate` | an older project gets the words of today | `skein migrate flow old` |
| `long-run` | a run of thirty lines | `skein run flows/thirty.skein` |
| `long-name` | a flow whose file has a very long name | `skein run flows/send-the-monthly-statement-of-account-to-every-customer-who-asked-for-it-on-paper.skein` |
| `long-sentence` | a line whose sentence has 150 letters | `skein run flows/sentence.skein` |
| `long-reason` | a run that failed for a reason of three sentences | `skein run flows/driver.skein` |

The list is `PICTURES` in [tests/look/pictures.py](../pictures.py). `tests/look/test_person.py` fails when a view has no line here.

## Use

Look at one in a terminal that is at least as wide. The colours are those of the terminal, so look in a light and in a dark one:

```console
cat tests/look/after/run-80.ansi
```

Make them again:

```console
uv run python -m tests.look.pictures tests/look/after
```

The ids of runs and the times are different each time. No test compares these files; `tests/look/test_person.py` tests what they show.
