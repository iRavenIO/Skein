# Ticket example

A help desk that answers tickets from its help pages. It shows what version 0.7.0 added to the language, and runs without a network: the model and the mail server are small stand-ins.

## Contents

| Name | What it is |
|---|---|
| `skein.toml` | The name of the project (part of every `ONCE` key), three driver bindings, and an executor that offers `container`. |
| `flows/` | [Two flows](flows/README.md): `answer-tickets.skein` and `welcome.skein`. |
| `steps/` | [Six steps](steps/README.md). |
| `desk.py` | The drivers `Model` and `Post`. `Post` writes each message as a line of `.runs/outbox.jsonl`. |
| `data/` | The input: `tickets.csv`, `customers.csv` and the help pages `help.md`. |

## Use

From this folder, with the repository environment (`uv sync` at the root):

```console
uv run skein check
uv run skein run flows/answer-tickets.skein --input help=data/help.md --input tickets=data/tickets.csv
uv run skein run flows/welcome.skein --input customers=data/customers.csv
uv run skein once list
```

```text
$ skein run flows/welcome.skein --input customers=data/customers.csv
flows/welcome.skein  1 scenario, 2 lines

ok       line  4  RUN the welcome for every customer                       1.6 s
                  [Welcome customer]
ok       line 10    the mail Good to have you! is sent to                  0.3 s
                    {customer.email} with the subject Welcome
                    Welcome customer 1
ok       line 10    the mail Good to have you! is sent to                  0.3 s
                    {customer.email} with the subject Welcome
                    Welcome customer 2

passed   2 lines in 1.6 s
         returned value: ["mail-ann@example.org", "mail-bob@example.org"]
         metrics: driver_calls 2
         see it with: skein show 20261224-202039-7e25
```

Run a flow twice: the second run passes with the same values, and `.runs/outbox.jsonl` has no second mail. Only the summary message is posted by each run. To send one mail again:

```console
uv run skein once forget "ann@example.org: Welcome" --yes
uv run skein once forget "Welcome customer" --yes
```

The first command forgets the mail, the second one the calls of the scenario around it.

## Dependencies

- Depends on the core in [src/skein](../../src/skein/README.md), and on nothing else.
- The rows 108 to 112 of the [test matrix](../../docs/12-testing.md#the-test-matrix) run on it.

## Rules

- No network and no real service. A driver gives the same answer each time.
- Each flow must pass `skein check`.

## Test

```console
cd ../..
uv run pytest tests/features/test_v070_example.py -q
```
