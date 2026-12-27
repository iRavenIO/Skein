# What is different from `before/`

Each row is one change of an output that is not a terminal, and its reason. `test_before.py` fails on a difference that no row allows, and on a row that no case uses. The exit codes and the output of `--json` have no row: they are the same.

| Row | What changed | Why |
|---|---|---|
| `see-runs` | A run that is unknown or has ended says `See the runs with: skein runs`. | The command to run next has one form. |
| `lint-flow` | `skein lint` of a flow file gives the command once. | It stood twice. |
| `input-form` | A wrong `--input` asks for `name=value`. | The helps and the other views say it so. |
| `failure` | A failure has three lines: what happened, why, what to do now. It is on the error stream, also where it was in the output. The first line is the sentence of before, with the place, and with the code of the problem at its end. | A person gets the reason and the next step, and a script gets an output without failures in it. The code finds the rule in docs/20. |
| `bare` | `skein` alone says what Skein does, the four commands that a new person needs, and where the full list is. It is on the error stream and the exit status is 2, as before. | It said that an argument is missing. |
| `usage` | A mistake in the arguments no longer shows the list of all options. The third line names the help that has it. | The list stood between the person and the sentence that says what is wrong. |
| `help` | Every command has `--color auto\|always\|never`. Every help says in one sentence what the command does, and every option says what it is for. `skein --help` lists the commands with their sentences. | A person can ask for colour in a pipe, and switch it off in a terminal. All commands, and 43 options in their helps, had a name and no word about them. |
| `command-added` | The refusal of a word that is no command lists the commands of today, `part` too. | 0.11.0 added `skein part`. |
| `pages` | `skein docs --check` ends with a failure after the names of the pages. | It ended with exit status 1 and did not say what to do. |
| `package-error` | An error in the code of a command package has three lines after its traceback. | The traceback is for its authors; the person is told so. |
| `line-end` | When a step or a `RUN` line ends, `skein run` writes `line 5: ok in 0.4 s`. The word is `ok`, `failed`, `skipped`, `otherwise`, `cached` or `once`; a line of a parallel branch has the branch behind it, as in its first line. The other lines are the same. | The output said when a line began, and not when it ended, how it ended or how long it took. |
| `run-failed` | A failed run also writes its failure in three lines on the error stream. The line `failure: ...` in the output stays. | The person had to look for the line that failed and for the command that goes on from there. |
| `log-file` | `skein show` says below a line that failed where its log file is: `log file: <path>`. | A person had to look for the file in the run folder. |
| `go-on` | A run that waits says at which line, and the command that goes on with it. | It said `paused` and not what to do. |

## In a terminal

What a person sees differently since the quiet order (T23.1 to T23.4) and since the three design reviews (T24.1 to T24.7, T25.1 to T25.9, CL5). None of it is in an output that is not a terminal, so `test_before.py` does not read this table; [test_person.py](test_person.py) and `tests/unit/look` test it.

| View | What changed | Why |
|---|---|---|
| Failures and warnings | One empty line stands before each. | It ran into the lines above it. |
| `run --pause` | One empty line stands before the question. The question has the keys and what they do, without marks between them: `Enter next line   c to the end   s show the line   q quit`. After `q` the state is `paused`. | The question looked like a line of the run, and its end was cut. |
| A command to copy | It has one form in every view: what it is for, dim and in lower case, and the command behind it, plain: `start one with: skein run <flow>`. Without room there it stands alone on the next line. Without room there it stands at the first column below an empty line, and goes on before an option, behind a `\`. | There were four forms, and a command broken over two lines cannot be copied. |
| `skein run` | The line stands first, with its number at the right: `line  3`, `line 14`. Then comes the sentence, and behind it the name of the scenario and the number of the pass, dim. | The longest name made the column of all lines, so `line 3` stood far from its sentence. |
| `skein run`, `skein show` | The time ends at the last column of the terminal, and at column 80 in a wider one. | It ended at another place in each run, and in a wide terminal far from its line. |
| `skein run` | A sentence is never cut. It goes on under itself, and the time stands on its first line. | At 40 columns several lines looked the same. |
| `skein run`, `skein show` | The word of the result is bold in its colour. No other coloured word is. | One did not see at once how the run ended. |
| `skein run`, `skein show` | What the run returned is plain, its label dim. The same for the reason in `show` of a failed run. | It is what the person came for. |
| `skein run`, `skein show` | The command to run next stands last, plain. What it is for is dim. | It was dim in some views and not in others. |
| `skein run`, `resume`, `rerun`, `step` | The failure below the result has no word of a state. It begins with the bold place. | `failed` stood three times on one screen. |
| `skein run`, `resume`, `rerun`, `step` | `try 1 failed: ...` goes away when it was the only try and the failure below says the same. | The same sentence stood twice. |
| `skein run`, `skein show` | One empty line stands before a line that waits. While other lines run, it stands below them. | It looked like one of the lines that are done. |
| `skein run` | The time at which a line that waits gives up stands on a line of its own. | Its end was cut in a narrow terminal. |
| Every failure | What to do stands before the reason, and the reason is dim and last. When a command to run next ends the text, the command stands last, plain, and the rest is dim. | A dim line stood between two plain ones. |
| `skein check`, `plan`, `run`, `resume`, `rerun`, `step` with problems | The last line counts them: `failed   2 problems in 1 file`, with the word in bold red. | The view just stopped. |
| `skein check` and `skein plan` without problems | The word `ok` of the last line is bold. | It is a result as that of a run. |
| `skein` alone, `skein --help` | The last line has the form of every command to run next: `all commands: skein --help`. | One was bold and the other plain. |
| `skein run`, the lines of a step | A line that says the same as the one before it stands once. | A step and its driver can say the same. |
| `skein config` | A value that has no room beside its name stands below it, whole, with its source. | It was cut to a few letters. |
| `skein show` of a run that waits | The result does not count the line that waits. | `skein run` said one line less for the same run. |
| Every failure | The code is dim. | It is a name to look up. |
| `Closest patterns:` | It stands alone on its line, and each pattern on a line of its own below it, two columns in. | The patterns ran into each other. |
| `skein run` | The heading counts lines: `2 scenarios, 4 lines`, and the result counts the same: a line that ran for three names is one. | One word counted steps, lines and rows. |
| `skein run`, a message of the engine | It goes on on the next line. | Its end was cut. |
| `skein show` | The lines below a long state word begin where the others begin. | They stood one or more columns off. |
| `skein --help` and every other help | One line of usage, groups with a bold head, one column of texts, short words for the values, no point at the end. The commands stand in the groups `run`, `look` and `project`. The last line names the help of one command. | Nineteen commands stood in one list, and the text had two left edges. |
| `skein config` | All its parts share their columns. | Each part had columns of its own. |
| `list drivers` | The names stand in one column, the values in the next: `can  send`. | They stood one behind the other. |
| `runs summary`, input sizes | Numbers end at the same place, and so does their heading. | They cannot be compared when they start at the same place. |
| `skein plan` | The first column is as wide as that of the states. | The sentences did not stand under those of the failures below. |
| `runs`, `runs summary`, `once list`, `plan`, `config --probe`, `list steps` below 60 columns | Each record stands alone: the state and the name, the other values below them, an empty line before the next one, no head. `list steps` has no empty line. | The columns were cut to a few letters each. |
| Every failure | The message begins on the line below its place when it does not fit beside it. | It broke after its first word. |
| The word `warning` | It is yellow and not bold. | It was stronger than `failed`. |
| `skein run`, `resume`, `rerun`, `step` | The heading has the path of the flow, `flows/orders.skein`; that of `skein step` has the sentence that was typed. | `show` and `plan` had the path, and a step had a name that nobody typed. |
| `skein run`, `resume`, `rerun` | A `RUN` line stands above its passes, and they stand two columns further in. | The numbers read 3, 5, 14, 14, 14, 9. |
| `resume`, `rerun` | A line that was done before is one dim row, `kept     line  3  ...`, without a time. `rerun` names the run it came from in the result. | The two commands said it in two forms. |
| `run` with parallel passes | `parallel: line 5, 3 passes, 1 at once, 0.0 s saved`. | The line was wider than 80 columns. |
| `run` with `OTHERWISE` | `try 1 failed: nobody has no address, so the letter is written by hand`, and `1 settled by OTHERWISE` in the result. The warning at the end is gone. | The same thing was said three times, and the view ended with a warning. |
| `skein show` | It counts the lines as the run did. A failed run says `because:`, a paused one `nothing runs while it waits; go on later with:` and, below the line that waits, until when. | The two views of one run said other words and other numbers. |
| `show <run> <line>` | It begins with a row of the view of a run. Labels are dim, values and outputs plain. `log: 1 line`. | Plain and dim changed without a rule. |
| `once list`, `once forget` | The key goes on below itself. The hash has 8 letters, the date is `24 Dec 18:38`. After `--yes` stands a result. | The key was cut, and the hash was whole. |
| `skein plan` | The numbers of the lines end under each other. A sentence goes on below itself. The step stands there only where its name is another one than that of the line. | Three sentences were cut, and two columns said the same. |
| `runs summary` | `failed passes` only when there is one. | `failed` stood there as a state and as a number. |
| `list steps` | The sentence is whole; only what the step does is cut. | The sentence is what one types. |
| `list drivers` | The type and the default are dim, the meaning is plain, in lower case and without a point. | All of it ran together. |
| `skein config` | Where a value comes from has one form, `from drivers/mail.yaml`, `from skein.toml` or `from drivers.mail`, and is plain. `default` stays dim. | What somebody had set could not be found. |
| `catalog`, `describe` | A step has a bold name, its sentence, columns for its parameters and outputs, and dim lines for the rest. A long id is cut in its middle. | The terminal showed raw Markdown, wider than itself. |
| A word that is no command | `'go' is not a command of skein`, the commands that are near, if there are any, and `skein --help`. | It listed all commands in one sentence. |
| Mistakes in the arguments | The name of the command and `error:` do not stand before the message. | The word `failed` says it. |
| `cache clear`, `docs`, `export`, `lint`, `migrate`, `plan --lock` | The last line is a result with a bold word. `lint` says `no problems in ../sample` or counts them, `migrate` counts its changes. | Some had no result, or one that looked like a row. |
| `runs` without a run | The command to start one is plain. | It was dim, though it is all there is to do. |
| `skein show` | A value goes on below itself, in its column, and has up to 200 letters. Its labels, such as `count:`, are dim. | It was cut though it is what the view is for, also where the terminal had room. |
| `skein run`, `skein show` | No line of a sentence, a name or a value stands under the time: three columns before it are free, in every line of the row. | The time read as the end of the sentence, and the next lines ran past it. |
| `skein run`, `skein show` below 60 columns | The state, the line and the time stand on one line, and the sentence, or the name and the value, on the next ones from the column of the text. | The sentence had 13 letters in a line, so each one took several lines. |
| `skein catalog` | The name of a kind has a rule below it. | It looked like the name of a step. |
| `skein catalog` | `codes`, `drivers` and `safe` stand there only when they are not `0 ok, 1 failed`, `none` and `yes`. `describe` has them all. | The same three lines stood in almost every step. |
| `catalog`, `describe` | One empty line stands between the parameters and the outputs. | Two tables looked like one. |
| Every view in a terminal wider than 80 columns | A text goes on in the next line at column 80. A command, a path, a log and a table have the whole width. | A reason was 110 columns wide below sentences of 80. |
| `run`, `show` and `resume` of a flow with a long name | The count stands behind the end of the name. | Alone on its line it looked like a part of the name. |
| `once list`, `once done`, `once forget` | The table has the run without its day, `200821-8441`, and the key has the columns. Below 60 columns the id is whole. | The key took more lines, and the day stands in the last column. |
| Every text that goes on in the next line | The last line has two words at least when the line before can spare one. | One word stood alone. |
| `skein step` | Its line has no number; the column stays empty. | It was `line 2` of a file that nobody saw. |
| `help-run` and the other helps | `--input NAME=VALUE`, `--env FILE`, `--driver NAME=fake:FILE`. | The options had their own name as their value. |
| A failure without a result below it | The word `failed` is bold. | It is the result of the view. |
| A command to copy | Under `uv run` it begins with `uv run`, and `--root` and `--env` are repeated. | The command failed when copied. |
| A failure | The command to run next ends it, also for a missing input, `once forget` and the worker. | `next` had other forms. |
| A missing file or project | One failure with one short path, and no `[Errno 2]`. | It read like a crash. |
| A path | From the current folder when that is shorter. | Long paths hid the sentence. |
| `skein:` | No failure begins with it. | Some did and others did not. |
| One problem | No line counts it. An unknown run reads the same after `show`, `resume` and `rerun`. | The count added nothing. |
| `skein resume --paused` | `No run is paused.` | It said nothing. |
| A run that passed with a failed pass | `4 lines in 3.5 s, 1 pass failed`, and the whole path of the failed passes. | `passed` hid the failure. |
| A run that passed after a failed line | It says which scenario ran for it. | No reason stood between `failed` and `passed`. |
| A skipped run, a dry run | The count stands before the reason; `dry run` is said once. | It was said twice. |
| A line that was never reached | `line 11 did not run`, without a state. | `skipped` meant two things. |
| `otherwise` in the column of states | `settled`. | It fits the column and matches the result. |
| `skein step` | A failure names the sentence, not the file that Skein wrote for it. | Nobody wrote that file. |
| `skein part start`, `next`, `end` in a terminal | No line of JSON, unless `--json`; `passed   run <run>`. | Raw JSON stood below the command to copy. |
| `skein part list` | Empty columns are left out; narrow, each part stands alone. | Three columns of `-` squeezed the sentence. |
| A run id | `show`, `resume`, `rerun`, `export` and `part` take its end when one run has it. | `once list` shows a run that `show` refused. |
| `skein runs` | A time is `25 Dec 03:05`. | Lists had two forms of a date. |
| The helps of `once list`, `once forget`, `once done` and the worker | `--flow NAME`, `record`, a first sentence and a text for each option. | An option had its own name as its value, or no text. |
| A command to copy | `once` has `--root` before `done` and `forget`; a project found from the path of the flow is named; a command package keeps its own options. | Copied commands failed. |
| A missing input | The command that was given stands again, with the names of its inputs; each value is `<value>`, and `name=@file` stays. | It said `run` for `plan` and `part start`, and lost the inputs. |
| A text in quotes | Its paths stay as they are. | It is a value, not a place. |
