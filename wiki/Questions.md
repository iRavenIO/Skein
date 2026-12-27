# Questions

Answers about Skein Core. The outputs are from real runs; `...` marks lines that were left out.

Most examples use one small project. Its `skein.toml` names a folder of steps and binds a driver `shop`:

```toml
[use]
steps = ["steps/"]

[drivers.shop]
use = "shop:Shop"
```

The real driver needs a token and reaches no shop, so its calls fail. `fixtures/shop.yaml` answers in its place:

```yaml
answers:
  price: 4.5
```

**First steps**

- [How do I install Skein?](#how-do-i-install-skein)
- [How do I run my first flow?](#how-do-i-run-my-first-flow)
- [How do I check a flow without running it?](#how-do-i-check-a-flow-without-running-it)

**Writing flows**

- [Why does my step not match the line?](#why-does-my-step-not-match-the-line)
- [Why does Skein say that no line produces my name?](#why-does-skein-say-that-no-line-produces-my-name)
- [Which names can a line use?](#which-names-can-a-line-use)
- [Why does it say that an input was not given?](#why-does-it-say-that-an-input-was-not-given)
- [What happens when a line fails, and can the run go on?](#what-happens-when-a-line-fails-and-can-the-run-go-on)
- [How do I run a line for each item of a list?](#how-do-i-run-a-line-for-each-item-of-a-list)

**Steps**

- [How do I write a step?](#how-do-i-write-a-step)
- [Can I try one step without writing a flow?](#can-i-try-one-step-without-writing-a-flow)
- [Why does my step fail with "output must have type"?](#why-does-my-step-fail-with-output-must-have-type)
- [How do I set a timeout for a line?](#how-do-i-set-a-timeout-for-a-line)
- [How do I test a flow without the real service?](#how-do-i-test-a-flow-without-the-real-service)

**Drivers and secrets**

- [How do I run a flow without reaching the real service?](#how-do-i-run-a-flow-without-reaching-the-real-service)
- [Where do I put an API key?](#where-do-i-put-an-api-key)
- [Will my key show up in a log?](#will-my-key-show-up-in-a-log)
- [Which settings does my project really use?](#which-settings-does-my-project-really-use)

**Runs, resume and cost**

- [What did my run do?](#what-did-my-run-do)
- [How do I get the result files out of a run?](#how-do-i-get-the-result-files-out-of-a-run)
- [I corrected a step. Must I run everything again?](#i-corrected-a-step-must-i-run-everything-again)
- [Ctrl-C stopped my run. How do I go on?](#ctrl-c-stopped-my-run-how-do-i-go-on)
- [How does a run wait for something?](#how-does-a-run-wait-for-something)
- [How do I not pay twice for the same call?](#how-do-i-not-pay-twice-for-the-same-call)
- [How do I not send the same letter twice?](#how-do-i-not-send-the-same-letter-twice)
- [How do I see what a run cost?](#how-do-i-see-what-a-run-cost)

**CI**

- [How do I run Skein in CI?](#how-do-i-run-skein-in-ci)
- [What do the exit statuses mean?](#what-do-the-exit-statuses-mean)
- [Can one flow run as several CI jobs?](#can-one-flow-run-as-several-ci-jobs)

**Faults**

- [Why does it say "cannot bind driver"?](#why-does-it-say-cannot-bind-driver)
- [Why does it say that my step is not safe to cache?](#why-does-it-say-that-my-step-is-not-safe-to-cache)
- [Why does `ONCE` ask for a name?](#why-does-once-ask-for-a-name)

**Limits**

- [Does Skein have a server or a scheduler?](#does-skein-have-a-server-or-a-scheduler)
- [Does it run on Windows, Kubernetes or Airflow?](#does-it-run-on-windows-kubernetes-or-airflow)
- [Can two single lines run at the same time?](#can-two-single-lines-run-at-the-same-time)
- [Does a dry run run my steps?](#does-a-dry-run-run-my-steps)

## How do I install Skein?

Install the package `skein-core` with Python 3.11 or later; the command and the import are called `skein`.

```console
pip install skein-core      # or, in a uv project: uv add skein-core
```

```text
$ skein --version
skein 0.11.1 (interface 1)
```

More: [README](../README.md#quickstart)

## How do I run my first flow?

Write a flow and a step, then give the flow to `skein run`. The project is in [examples/quickstart](../examples/quickstart/README.md):

```text
$ skein run flows/hello.skein --input name=Ada
flows/hello.skein  1 scenario, 1 line

ok       line 3  greet {input.name}  Main                                  0.4 s
         greeting Ada

passed   1 line in 0.4 s
         see it with: skein show 20261227-025623-93c6
```

More: [concepts](../docs/01-concepts.md)

## How do I check a flow without running it?

`skein check` reads and plans every flow of the project and runs no step.

```text
$ skein check
ok       no problems
```

`skein plan` shows the step of each line of one flow:

```text
$ skein plan flows/hello.skein --input name=Ada
flows/hello.skein  inputs: name

line     sentence                 name   runs on
line 3   THEN greet {input.name}  greet  local

ok       1 step, no problems
```

More: [the command line](../docs/11-config-cli-api.md#cli)

## Why does my step not match the line?

The words after the keyword must fit the sentence of a step; Skein names the closest ones.

```text
$ skein run flows/typo.skein --env .env.example
failed   flows/typo.skein:3:3  P002
         no THEN step matches 'the number of page is counted'
         Closest patterns:
           the number of pages is counted
           the letter to {who} is sent
           the price of {item}
         Each step line is the sentence of one step.
```

Here `page` must be `pages`. `skein list steps` prints every sentence.

More: [step lines](../docs/20-language.md)

## Why does Skein say that no line produces my name?

A `{name}` reads only an input, a setting or what an earlier line gave.

```text
$ skein run flows/unknown.skein --env .env.example
failed   flows/unknown.skein:3:3  D001  no line produces nobody
         Read an output of a line, named by AS or by the step name.
         A line can read only what an earlier line gave.
```

More: [names and values](../docs/09-data-and-context.md)

## Which names can a line use?

`skein scope <flow> <line>` lists them with their types.

```text
$ skein scope flows/order.skein 7 --env .env.example
name           what it is
{offer.price}  float
{paper.bill}   File
{input.item}   input of the flow
{input.count}  input of the flow
{input.who}    input of the flow
```

More: [the scope at a line](../docs/11-config-cli-api.md#the-scope-at-a-line)

## Why does it say that an input was not given?

A line reads `{input.name}`, so the run needs `--input name=<value>`.

```text
$ skein run flows/hello.skein
failed   flows/hello.skein:3:5  P012  input name was not given
         A line of the flow reads this input.
         run it with: skein run flows/hello.skein --input name=<value>
```

`--input name=@file.txt` gives the text of a file.

More: [run inputs](../docs/11-config-cli-api.md#run-input-precedence)

## What happens when a line fails, and can the run go on?

The run fails, unless the line says with `OTHERWISE` or `ON` what is done then.

```skein
FLOW: Else

  GIVEN the price of {input.item}
    AS [offer]
    OTHERWISE the line is skipped
  THEN the letter to ann is sent
```

```text
$ skein run flows/else.skein --input item=tea --env .env.example
...
         try 3 failed: the shop is not reachable, so the line is skipped
ok       line 6  the letter to ann is sent                                 1.0 s
         sent to ann

passed   2 lines in 15 s, 2 tries more, 1 settled by OTHERWISE
...
```

More: [OTHERWISE](../docs/20-language.md#otherwise-what-is-done-instead)

## How do I run a line for each item of a list?

Put the line in a `SCENARIO OUTLINE` with `PER`, and call it with `RUN`.

```skein
FLOW: Each

  RUN one letter for each person [Letter]
    AS [all]
  RETURN {all.results}

  SCENARIO OUTLINE: Letter
    THEN the letter to {person.name} is sent
      AS [mail]
    RETURN {mail.id}
    PER [person] IN {input.people}
      IN PARALLEL {2}
```

`people.csv` has the column `name` and two rows. Give its path, not `@people.csv`, which would pass the text of the file.

```text
$ skein run flows/each.skein --input people=people.csv --env .env.example
...
passed   2 lines in 1.8 s
         parallel: line 3, 2 passes, 2 at once, 0.7 s saved
         returned value: ["letter-ann", "letter-bob"]
...
```

More: [large sources](../docs/19-large-sources.md)

## How do I write a step?

A step is a Python function with a decorator that holds its sentence.

```python
from skein import Result, then


@then("greet {name}", outputs={"greeting": str})
def greet(ctx, name):
    """Say hello to someone."""
    ctx.log.info("greeting %s", name)
    return Result(0, outputs={"greeting": f"Hello, {name}!"})
```

```text
$ skein describe greet
greet
  THEN greet {name}
  Say hello to someone.
  parameter  type
  name       str

  output     type
  greeting   str
  codes: 0 ok, 1 failed
  drivers: none
  safe: yes
...
```

More: [steps](../docs/05-steps.md)

## Can I try one step without writing a flow?

Yes: `skein step` runs one line.

```text
$ skein step 'THEN the letter to eve is sent' --env .env.example
THEN the letter to eve is sent  1 line

ok               the letter to eve is sent                                 0.4 s
         sent to eve

passed   1 line in 0.4 s
...
```

More: [the command line](../docs/11-config-cli-api.md#cli)

## Why does my step fail with "output must have type"?

The step returned a value that is not of the type in `outputs`.

```python
@then("the number of pages is counted", outputs={"pages": int})
def pages(ctx):
    return Result(0, outputs={"pages": "two"})
```

```text
$ skein run flows/pages.skein --env .env.example
...
         flows/pages.skein:3:3  error: output pages must have type int
...
```

More: [output types](../docs/05-steps.md#output-types)

## How do I set a timeout for a line?

Write `TIMEOUT` under it; a step that is safe to repeat is tried again.

```skein
FLOW: Report

  THEN the long report is built
    TIMEOUT 1 s
```

The step sleeps three seconds:

```text
$ skein run flows/report.skein --env .env.example
flows/report.skein  1 line

failed   line 3  the long report is built                                  9.2 s
         try 1 failed: killed after 1 s
         tries again in 2 s
         try 2 failed: killed after 1 s
         tries again in 4 s
         try 3 failed: killed after 1 s
...
         flows/report.skein:3:3  timeout: killed after 1 s
         The line took longer than it may.
...
```

`RETRY <n> TIMES EVERY <d>` changes the tries.

More: [retry](../docs/05-steps.md#retry)

## How do I test a flow without the real service?

Call `run_flow` in a test and give it a fake for each driver.

```python
from skein.testing import fake, run_flow

from shop import Shop


def test_the_order_is_written():
    run = run_flow(
        "flows/order.skein",
        inputs={"item": "tea", "count": 2, "who": "ann"},
        drivers={"shop": fake(Shop, answers={"price": 4.5})},
    )
    assert run.status == "passed", run.explain()
    assert run.outputs("offer") == {"price": 4.5}
```

The driver has a required secret, so the test run had its variable set.

```text
$ SKEIN_DRIVERS__SHOP__TOKEN=test-token-1234 python -m pytest -q -p no:cacheprovider tests
.                                                                        [100%]
1 passed in 3.60s
```

More: [testing](../docs/12-testing.md)

## How do I run a flow without reaching the real service?

`--driver <name>=fake:<file>` puts a scripted fake in the place of a driver.

```text
$ skein run flows/order.skein --input item=tea --input count=2 --input who=ann --driver shop=fake:fixtures/shop.yaml
...
passed   3 lines in 2.9 s
         returned bill: steps/0002-paper/files/bill.txt
         metrics: cost_usd 0.002, driver_calls 1
...
```

The secrets of the real driver are not needed for the fake.

More: [fakes](../docs/08-drivers.md#fakes)

## Where do I put an API key?

In an environment variable, set in the shell or in a file that you give with `--env`; a flow and `skein.toml` never hold it.

The driver declares `token: str = setting(secret=True, ...)`. Its variable is `SKEIN_DRIVERS__SHOP__TOKEN`:

```text
$ skein run flows/order.skein --input item=tea --input count=2 --input who=ann
failed   skein.toml:1:1  C003  drivers.shop.token is required and has no value
         Set SKEIN_DRIVERS__SHOP__TOKEN in the environment.
         What it belongs to cannot start without it.
```

A step can declare a variable itself with `env=["DEMO_TOKEN:secret"]`. Without it:

```text
$ skein run flows/secret.skein --env .env.example
failed   flows/secret.skein:3:3  P017
         environment variable DEMO_TOKEN is not set
...
```

More: [secrets](../docs/10-security.md#secrets)

## Will my key show up in a log?

A declared secret is replaced by `***` in logs, outputs and messages. This is a safety net: a step that changes the value before it prints it gets past it.

A step printed `ctx.log.info("token is %s", os.environ["DEMO_TOKEN"])`:

```text
ok       line 3  the token is printed                                      0.4 s
         token is ***
```

More: [secrets](../docs/10-security.md#secrets)

## Which settings does my project really use?

`skein config` prints each one and where it comes from.

```text
$ skein config --env .env.example
drivers.shop
  token                       ***    from the environment
  call_retries                3      default
...
```

More: [settings](../docs/17-settings-and-services.md)

## What did my run do?

`skein show` lists the lines of the last run with their outputs.

```text
$ skein show last
flows/order.skein  run 20261227-025736-4bcf, 27 December, 02:57

cached   line 3  offer   price: 4.5                                        1.4 s
ok       line 5  paper   bill: steps/0002-paper/files/bill.txt             0.9 s
ok       line 7  letter  id: "letter-ann"                                  1.0 s
...
```

`skein show last 7` shows one line with its log, `--json` is for programs, and `skein runs` lists the runs.

More: [what a run leaves behind](../docs/11-config-cli-api.md#what-a-run-leaves-behind)

## How do I get the result files out of a run?

`skein export <run> <folder>` copies what the run returned.

```text
$ skein export last out
ok       exported 1 file to out
```

More: [skein export](../docs/11-config-cli-api.md#skein-export)

## I corrected a step. Must I run everything again?

No: `skein rerun <run> --from <line>` starts a new run and keeps the results of the lines before it.

```text
$ skein rerun 025820-6f29 --from 7 --env .env.example
flows/order.skein  3 lines

kept     line 5  the bill for {input.count} at {offer.price}
                 is written
once     line 7  the letter to {input.who} is sent                         0.7 s

passed   3 lines in 0.8 s
         kept from run 20261227-025820-6f29
...
```

`rerun` has no `--driver` option.

More: [run controls](../docs/21-run-controls.md)

## Ctrl-C stopped my run. How do I go on?

`skein resume <run>` continues from the journal. A second engine on the same run is refused.

While a run was going, in another terminal:

```text
$ skein resume last --env .env.example
failed   R002  run is locked by process 82164
         Wait for the other engine to finish.
         Skein could not use it now.
```

After Ctrl-C in the first one:

```text
$ skein resume last --env .env.example
flows/slow.skein  1 line

ok       line 3  the long report is built                                  3.5 s

passed   1 line in 3.5 s
...
```

More: [what resume does](../docs/15-failure-modes.md#what-resume-does-with-an-unfinished-attempt)

## How does a run wait for something?

A `WAIT` line pauses the run, and `skein resume` checks again later. Nothing runs in between.

```skein
FLOW: Gate

  WAIT until approved.txt exists
  THEN the letter to ann is sent
```

```text
$ skein run flows/gate.skein --env .env.example --wait exit
...
waiting  line 3  WAIT until approved.txt exists
         until 27 December, 03:58 at the latest

paused   0 lines in 1.0 s
...
$ touch approved.txt
$ skein resume last --env .env.example
...
ok       line 4  the letter to ann is sent                                 0.6 s
...
```

Without `--wait exit` the command stays and waits. To check every paused run on a schedule, use `skein resume --paused`.

More: [execution](../docs/03-execution.md)

## How do I not pay twice for the same call?

Give a read-only step `cache=True`; the same values then give the stored result.

```python
@given("the price of {item}", drivers={"shop": ["price"]}, outputs={"price": float}, cache=True)
```

```text
cached   line 3  the price of {input.item}                                 1.4 s
```

`--no-cache` runs it again, and `skein cache clear` removes the results.

More: [the result cache](../docs/05-steps.md#the-result-cache)

## How do I not send the same letter twice?

Write `ONCE` under the line; the line also needs a name with `AS`.

```skein
  THEN the letter to {input.who} is sent
    AS [letter]
    ONCE for the customer {input.who}
```

The second run with the same value says `once` and does not call the step:

```text
once     line 7  the letter to {input.who} is sent                         0.8 s
```

```text
$ skein once list
state    hash      key                          run          written
done     d44fac88  shop / Order / letter / bob  025816-5196  27 Dec 02:58
$ skein once forget 'bob' --yes
...
ok       1 record removed
```

More: [ONCE](../docs/20-language.md#once-do-a-thing-once-over-all-runs)

## How do I see what a run cost?

A step counts it with `ctx.metrics.add`, and the run prints the sum.

```python
ctx.metrics.add("cost_usd", 0.002)
```

```text
         metrics: cost_usd 0.002, driver_calls 1
```

Skein has no price list: the number is what your step or driver adds.

More: [what ctx offers](../docs/05-steps.md#what-ctx-offers)

## How do I run Skein in CI?

Run `skein check` before the flows, and read the exit status of `skein run`. `--ci-sections github` or `gitlab` folds the output of each line.

```text
$ skein check --strict --env .env.example
ok       no problems
$ skein run flows/two.skein --env .env.example --ci-sections github
...
::group::line 3 · the letter to ann is sent
ok       line 3  the letter to ann is sent                                 0.5 s
         sent to ann
::endgroup::
...
```

More: [CI sections](../docs/11-config-cli-api.md#ci-sections)

## What do the exit statuses mean?

0 passed, 1 failed, 2 invalid and nothing ran, 3 paused, 4 Skein or the run store failed, 5 passed with problems.

```yaml
# GitLab: show a warning, not a failure, for a paused run or a run with problems
allow_failure:
  exit_codes: [3, 5]
```

More: [exit statuses](../docs/11-config-cli-api.md#exit-statuses)

## Can one flow run as several CI jobs?

Yes: `skein part` runs a flow in parts, one command for each job.

```text
$ skein part start flows/two.skein --to 3 --env .env.example
...
paused   1 line in 0.4 s
         see it with: skein show 20261227-030335-6f82
         stopped after line 3 [first]; continue:
         skein part next 20261227-030335-6f82 --env .env.example
$ skein part next last --env .env.example
...
kept     line 3  the letter to ann is sent
ok       line 5  the letter to bob is sent                                 0.5 s
...
$ skein part end last --env .env.example
passed   run 20261227-030335-6f82
```

The jobs need the same run folder, or a [run store](../docs/16-placement.md). `part` has no `--driver` option.

More: [run controls](../docs/21-run-controls.md)

## Why does it say "cannot bind driver"?

Skein could not import what `use` names in `skein.toml`; the message has the Python error.

```text
$ skein check
failed   skein.toml:1:1  R005
         cannot bind driver shop: cannot import name 'DriverError' from 'skein'
         (.../skein/__init__.py)
...
```

Here the module must use `from skein.sdk import DriverError`.

More: [drivers](../docs/08-drivers.md)

## Why does it say that my step is not safe to cache?

`cache=True` is allowed only when every capability that the step uses is read-only or idempotent.

```text
failed   flows/order.skein:3:3  P032
         step price asks for the result cache, but this line is not safe
         to repeat
         Cache only steps whose drivers are read-only or idempotent.
```

More: [the result cache](../docs/05-steps.md#the-result-cache)

## Why does `ONCE` ask for a name?

The name of the line is part of the key of what was done.

```text
failed   flows/order.skein:8:5  P047
         a line whose ONCE has a value has no name of its own
         Write AS [<name>] under the line: the name is part of what is
         done once.
```

More: [problem codes](../docs/20-language.md#problem-codes)

## Does Skein have a server or a scheduler?

No. `START every day at 07:30` states when a flow is meant to run; your scheduler runs `skein run`, and `skein resume --paused` for runs that wait.

More: [roadmap](../docs/14-roadmap.md)

## Does it run on Windows, Kubernetes or Airflow?

No. Windows is not supported, and there is no Kubernetes, Temporal, Argo Workflows or Airflow executor. Containers on one machine come from [skein-platform](https://github.com/iRavenIO/skein-platform).

More: [roadmap](../docs/14-roadmap.md)

## Can two single lines run at the same time?

No, single lines run one after the other. The passes of an outline, and whole scenarios, run at the same time with `IN PARALLEL`.

More: [parallel scenarios](../docs/20-language.md#parallel-scenarios)

## Does a dry run run my steps?

Some of them: it skips `WAIT` lines and steps that can change something through a driver, and runs the others, so it is not the same as `skein check`.

```text
$ skein run flows/order.skein --input item=tea --input count=2 --input who=cy --dry-run --driver shop=fake:fixtures/shop.yaml --env .env.example
...
ok       line 7  the letter to {input.who} is sent                         0.7 s
         sent to cy

passed   3 lines in 2.7 s, dry run
...
```

More: [dry run](../docs/03-execution.md#8-dry-run)
