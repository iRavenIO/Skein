# Steps

## Start

### every

    START every {interval:duration}

The flow is meant to run again and again, with this time between two starts.

| Parameter | Type | Description |
|---|---|---|
| interval | duration | the time between two starts, 1 minute or more |

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein.builtin.start:Every`

### every_day

    START every day at {time}

The flow is meant to run once a day, in the time zone of the project.

| Parameter | Type | Description | Rules |
|---|---|---|---|
| time | str | the time of the day, from 00:00 to 23:59 | required\|regex:([01]\d\|2[0-3]):[0-5]\d |

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein.builtin.start:EveryDay`

### merge_request_opened

    START a merge request is opened in group/app

Match a pipeline for a newly opened merge request.

| Parameter | Type | Description |
|---|---|---|
| repo | str | the repository path, for example group/app |

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein_sample.steps.merge_request_opened:merge_request_opened`

## Task

### assign

    THEN assign 2 reviewers from platform

Assign generated sample reviewers to merge request 42.

| Parameter | Type | Description |
|---|---|---|
| n | int | how many reviewers to assign |
| group | str | the group the reviewers come from |

| Output | Type |
|---|---|
| reviewers | list[str] |

- Codes: 0 ok, 1 failed
- Drivers: gitlab (assign_reviewers)
- Safe: yes
- Id: `skein_sample.steps.assign:assign`

### checklist

    THEN post the checklist on 42

Post a checklist from a data table (columns item and state) on a merge request.

| Parameter | Type | Description |
|---|---|---|
| mr | int | the merge request number |

| Output | Type |
|---|---|
| items | int |

- Codes: 0 ok, 1 failed
- Drivers: gitlab (post_note)
- Safe: no
- Takes a data table: yes
- Id: `skein_sample.steps.checklist:checklist`

### classify

    THEN classify the risk of {collect.diff} as low, medium, high

Classify a patch into one of the supplied risk levels.

| Parameter | Type | Description |
|---|---|---|
| diff | file | the patch to read |
| levels | list | the allowed labels, lowest first |

| Output | Type |
|---|---|
| risk | str |
| reason | str |

- Codes: 0 ok, 1 failed, 2 high_risk
- Drivers: model (classify)
- Safe: yes
- Id: `skein_sample.steps.classify:classify`

### collect

    THEN collect the changed files of 42

Collect changed paths and the merge request patch.

| Parameter | Type | Description |
|---|---|---|
| mr | int | the merge request number |

| Output | Type |
|---|---|
| files | list[str] |
| diff | File |

- Codes: 0 ok, 1 failed
- Drivers: gitlab (changed_files, diff)
- Safe: yes
- Id: `skein_sample.steps.collect:collect`

### comment

    THEN comment looks good on 42

Post a note on a merge request.

| Parameter | Type | Description |
|---|---|---|
| text | str | what the note says |
| mr | int | the merge request number |

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: gitlab (post_note)
- Safe: no
- Id: `skein_sample.steps.comment:Comment`

### fix

    THEN fix the failing checks

Write the model's scripted sample fix.

Parameters: none

| Output | Type |
|---|---|
| patch | File |

- Codes: 0 ok, 1 failed
- Drivers: model (propose_fix)
- Safe: yes
- Id: `skein_sample.steps.fix:fix`

### judge

    THEN judge the fix with the rubric

Judge the scripted sample fix against the doc-string rubric.

Parameters: none

| Output | Type |
|---|---|
| reason | str |

- Codes: 0 ok, 1 failed, 2 rejected
- Drivers: model (judge)
- Safe: yes
- Id: `skein_sample.steps.judge:judge`

### list_checks

    THEN list the checks in checks.yaml

Read a YAML list of checks.

| Parameter | Type | Description |
|---|---|---|
| f | file | the YAML file that lists the checks |

| Output | Type |
|---|---|
| checks | list[str] |

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein_sample.steps.list_checks:list_checks`

### notify

    THEN notify the channel ops about the failed run

Post a notification about the named workflow failure.

| Parameter | Type | Description |
|---|---|---|
| channel | str | the channel to post in |
| text | str | what to tell it |

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: chat (post)
- Safe: no
- Id: `skein_sample.steps.notify:notify`

### pick

    WHEN pick {value:json}

Take one value, such as a field of a row, so that routes and later lines can read it.

| Parameter | Type | Description |
|---|---|---|
| value | json |  |

| Output | Type |
|---|---|
| value | any |

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein.builtin.pick:Pick`

### score

    THEN score the check tests

Score one readiness check.

| Parameter | Type | Description |
|---|---|---|
| check | str | the check to score |

| Output | Type |
|---|---|
| value | int |

- Codes: 0 ok, 1 failed
- Drivers: model (score)
- Safe: yes
- Id: `skein_sample.steps.score:score`

### sum

    THEN sum [1, 2, 3]

Sum the scores returned by the check passes.

| Parameter | Type | Description |
|---|---|---|
| values | json | a JSON list of whole numbers |

| Output | Type |
|---|---|
| total | int |

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein_sample.steps.sum:sum`

## Wait

### wait_duration

    WAIT 2s

Wait for the supplied duration.

| Parameter | Type | Description |
|---|---|---|
| d | duration | how long to wait |

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein_sample.steps.wait_duration:WaitDuration`

### wait_file

    WAIT until ready.txt exists

Wait until the named file appears.

| Parameter | Type | Description |
|---|---|---|
| f | str | the path of the file |

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein_sample.steps.wait_file:wait_file`

### wait_for_approval

    WAIT for approval from lead

Ask a person to approve and wait for the answer.

| Parameter | Type | Description |
|---|---|---|
| user | str | the person who must approve |

| Output | Type |
|---|---|
| approved_by | str |

- Codes: 0 ok, 1 failed, 2 rejected
- Drivers: chat (ask_approval, approval_state)
- Safe: yes
- Id: `skein_sample.steps.wait_for_approval:WaitForApproval`

## Watch

### watch_budget

    WATCH the budget before each step

Stop the run when its token budget is used up.

Parameters: none

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein_sample.steps.watch_budget:watch_budget`

### watch_steps

    WATCH every step

Log each completed step event.

Parameters: none

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein_sample.steps.watch_steps:watch_steps`

## Otherwise

### the_line_is_done_again

    OTHERWISE the line is done again

After a lost answer the line stays failed in this run, and the next run does it again. The thing may then happen twice. Only under a line with ONCE.

Parameters: none

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein.builtin.otherwise:LineIsDoneAgain`

### the_line_is_skipped

    OTHERWISE the line is skipped

The line counts as skipped, with its failure as the reason, and the flow goes on.

Parameters: none

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein.builtin.otherwise:LineIsSkipped`
