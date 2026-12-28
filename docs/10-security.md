# 10 · Security

Skein pipelines read content that nobody on the team wrote (a diff, an issue, a model answer) and then act with real credentials. This document says what the design guarantees, and what it does not.

## Secrets

| Rule | How |
|---|---|
| A secret is an environment variable declared with `:secret` by a step, a driver or the settings of a [binding](17-settings-and-services.md#variables-of-a-binding) or a [service](17-settings-and-services.md#variables-of-a-service), or a setting of either declared with `secret=True`. | `env = ["GITLAB_TOKEN:secret"]`; `token: str = setting(secret=True)` |
| Secrets come only from the environment. | shell > `--env` file > nothing. `[env]` in `skein.toml` is for non-secret defaults; a secret name there is plan problem `P027`, using the source name after a driver's `env` map. |
| A step job never holds a secret value. | `job.env` maps the name the step sees to the name to read; the worker reads values where it runs. A secret setting travels the same way: `job.json` holds only the variable name (`secret_settings`), the worker reads the value and gives it to the driver as `self.config`. |
| A secret setting is never written in a file. | It comes only from the environment (`SKEIN_DRIVERS__<BINDING>__<FIELD>`). A secret in `config/drivers/<binding>.yaml` is plan problem `C004`. Its value is masked in `step.jsonl`, the run log, outputs and error messages like every secret ([17](17-settings-and-services.md#masking)). |
| A step that writes to an input is found, not stopped. | At the end of a run each input is compared with the start ([09](09-data-and-context.md#inputs-stay-unchanged)). A read-only mount comes with the container executor. |
| A step gets only what it declared. | The local executor builds the subprocess environment from the declared names. |
| Before a run starts, every secret of its lines is known to be defined where the line runs. | The planner asks each executor instance by name (`check_secrets`); a missing one is `P048`, and beside the engine `P017` or `C003`. No value is compared or shown ([16](16-placement.md#secrets-of-an-instance)). |
| A flow can name a secret, never show it. | There is no `{env.…}`. A secret project setting (`{config.token}`) goes only to a parameter of a step line, as the name of its variable ([17](17-settings-and-services.md#project-settings)). Run inputs are non-secret by definition. |
| Secrets do not reach the run folder. | The worker replaces every secret value with `***` in outputs, metric names, the result message, logs and the driver store before writing them. Outputs, metric names and driver-store values are masked as values (each string of the JSON value), never as serialized JSON text. Forms masked for each secret: the value; standard, URL-safe and unpadded base64 of its UTF-8 bytes; the URL-encoded form; the JSON-escaped form, for JSON nested up to 4 deep. A multi-line secret also masks each of its lines of 8 or more characters, counted without the blanks around it, as it is and in the same JSON forms, so a key printed or logged line by line is masked. The secret and each such line are also masked as Python's `repr` writes them, as text and as bytes, and as `ascii` does, also in JSON: `KeyError('...')` shows a secret in this way. A secret of up to 10,000 characters is also masked as `repr` of `repr`, and as `repr` of its JSON (nested up to 2 deep). A secret that is not valid UTF-8 is masked too, and its base64 and URL forms are those of its bytes. No line is left out for being common: with a JSON key file as a secret, a line such as `"type": "service_account",` is masked wherever it stands, also in text that holds no secret. Secrets shorter than 4 characters are not masked. An output that needed masking also raises a warning. |
| A secret that a driver makes itself is masked too. | A driver that gets a short-lived token for a key calls `self.secret(token)` before it uses it. From then on the token is masked everywhere in that job, in the same forms ([08](08-drivers.md#secrets-a-driver-makes)). |
| Secrets do not reach the console. | The same masking is applied to log lines printed when a job ends. Live streaming is not implemented. |

When a driver or a service cannot be loaded, no contract says which of its variables are secret, so in its error Skein masks the value of a variable only when the name tells of a secret (`KEY`, `TOKEN`, `SECRET`, each also in the plural, `PASSWORD`, `PASSPHRASE`, `PASS`, `PWD`, `CREDENTIAL`, `CREDS`, `AUTH`, `BEARER`, `DSN`, or a URL with user info) or the value looks like one (12 characters or more with letters and digits mixed in a word, and no date, path or URL).

Masking by value is a safety net, not a proof: a step that transforms a secret before printing it defeats it. The real control is the declaration: review what each step declares in `env`.

The URL-encoded form uses `urllib.parse.quote(value, safe="")`. Masking also covers dictionary keys.

Nested JSON is a JSON text held as a string inside another JSON text. A secret is masked in it up to 4 deep, with each level written as Python's `json.dumps` writes it, with `ensure_ascii` on or off, mixed in any order.

Every place of every form is found, also places that overlap. Those that overlap become one `***`; text outside all places stays. Two exceptions keep JSON whole:

- A mask that would begin inside an escape, such as the `n` of `\n`, takes the whole escape.
- Where one place adds only a quotation mark to another, and that mark closes a JSON string, the mark stays.

Not masked:

- JSON nested 5 or more deep, if the secret has a character that JSON escapes.
- JSON that another program escapes differently, for example `\/` for `/`, or capital letters in `\u00E9`.
- Other encodings, for example hex, HTML entities, compressed text, or base64 or URL encoding of a longer text that holds the secret.
- A secret cut in two, for example split over two records or shortened.
- One line of a multi-line secret, if it has fewer than 8 characters, or if an encoding other than the JSON or `repr` above changes it.
- Of a secret that itself looks like JSON, quotation marks, blanks and `,:{}[]` can stay visible outside a plain `repr`. Its letters are masked.

A secret of thousands of lines is masked too: 1 MB of text takes well under 2 seconds with a secret of 5000 lines. Lines that nearly all hold the same text make it slower.

The worker masks its stdout and stderr, including child-process output, line by line. Output still in the pipe when a worker crashes can be lost.

## Control characters

A service can put control characters into its answer. In a terminal they can change colours, move the cursor, overwrite a line or set the title of the window.

| Text | What happens |
|---|---|
| `Driver.excerpt` | One line without them ([08](08-drivers.md#text-of-a-service-in-a-message)). |
| What a command writes, such as the error of a step, a driver or a check, and a log in `skein show` | For a program (a pipe, a CI job) each one has a visible form, such as `\x1b` or `\u202e`. For a person it is a space. New lines stay. The colours of Skein stay. |
| What a step prints during a run | It stays as it is: it is the output of your program. From a traceback on it has the visible form. |
| `step.log`, the records of calls, the trace and the other files of a run | The raw text stays, masked: it shows what the service did send. Open such a file with a tool that shows control characters, not with `cat`. No command prints `DriverError.data`. |
| `--json` | DEL, C1, U+2028, U+2029, the signs of direction and half a surrogate pair are escaped too, as JSON escapes C0. No value changes. |

Half a surrogate pair in an error message, or in the record of a call, is written as `\udc80`: a file cannot hold it.

## Untrusted data

```mermaid
flowchart LR
    U["Untrusted content<br/>a diff, a comment, a model answer"] --> O["Step outputs<br/>typed values"]
    O --> A["Arguments of later steps"]
    O --> R["Routes<br/>compare one output with a fixed value"]
    O -. "never" .-> X["Which step a line runs"]
    O -. "never" .-> Y["Which scenario a jump goes to"]
    O -. "never" .-> Z["The text of a line"]
```

| Guarantee | Why it holds |
|---|---|
| Data cannot change the workflow's shape. | Lines are matched at plan time, as written. Scenario names in jumps and calls are fixed text. |
| Data cannot inject syntax. | A reference is passed as a typed value and never parsed again. |
| Data can only pick between edges the author wrote. | A route compares one output of its own step with a literal. |
| A loop driven by data ends. | Every jump back has a cap. |
| A step cannot use a capability it did not declare. | `ctx.drivers` exposes only declared capabilities; the catalog shows them. |

The engine's responsibility ends there. Skein is a workflow system: it keeps the shape of a workflow fixed. Judging the **content** of a value (is this model answer sensible, is this text safe to post) is the job of a step, written with the drivers it declares, and placed in the flow by its author like any other line.

## Not enforced

| Gap | Planned |
|---|---|
| Step code can open sockets and files by itself. | Run the job on an executor that isolates it, with network policy tags. `skein check --strict` flags direct network imports. |
| Step packages are trusted code. | Only packages listed in `[use]` are loaded; `skein.lock` pins which step answers each line. |
| Files written by steps (a `File` output, the work directory) are not masked. | Out of scope; a step must not write a secret to a file. |
| The inline executor does not isolate the environment. | It is for tests only: it can be chosen through `skein.testing` and the Python API, never in `skein.toml` or on the command line. Configuring it gives project problem `R005`. |

## The run folder

`.runs/` holds inputs, outputs and logs of real work. It contains no secrets by the rules above, but it can contain private data (a diff, a model answer). Treat it like build artifacts: do not publish it, and set an expiry where CI stores it.
