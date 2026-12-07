# Steps

## When

### merge_request_opened

    When a merge request is opened in {repo}

Match a pipeline for a newly opened merge request.

| Parameter | Type | Description |
|---|---|---|
| repo | str |  |

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein_sample.steps.merge_request_opened:merge_request_opened`

## Then

### assign

    Then assign {n:int} reviewers from {group}

Assign generated sample reviewers to merge request 42.

| Parameter | Type | Description |
|---|---|---|
| n | int |  |
| group | str |  |

| Output | Type |
|---|---|
| reviewers | list[str] |

- Codes: 0 ok, 1 failed
- Drivers: gitlab (assign_reviewers)
- Safe: yes
- Id: `skein_sample.steps.assign:assign`

### classify

    Then classify the risk of {diff:file} as {levels:list}

Classify a patch into one of the supplied risk levels.

| Parameter | Type | Description |
|---|---|---|
| diff | file |  |
| levels | list |  |

| Output | Type |
|---|---|
| risk | str |
| reason | str |

- Codes: 0 ok, 1 failed, 2 high_risk
- Drivers: model (classify)
- Safe: yes
- Id: `skein_sample.steps.classify:classify`

### collect

    Then collect the changed files of {mr:int}

Collect changed paths and the merge request patch.

| Parameter | Type | Description |
|---|---|---|
| mr | int |  |

| Output | Type |
|---|---|
| files | list[str] |
| diff | File |

- Codes: 0 ok, 1 failed
- Drivers: gitlab (changed_files, diff)
- Safe: yes
- Id: `skein_sample.steps.collect:collect`

### comment

    Then comment {text} on {mr:int}

Post a note on a merge request.

| Parameter | Type | Description |
|---|---|---|
| text | str |  |
| mr | int |  |

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: gitlab (post_note)
- Safe: no
- Id: `skein_sample.steps.comment:Comment`

### fix

    Then fix the failing checks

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

    Then judge the fix with the rubric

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

    Then list the checks in {f:file}

Read a YAML list of checks.

| Parameter | Type | Description |
|---|---|---|
| f | file |  |

| Output | Type |
|---|---|
| checks | list[str] |

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein_sample.steps.list_checks:list_checks`

### notify

    Then notify the channel {channel} about {text}

Post a notification about the named workflow failure.

| Parameter | Type | Description |
|---|---|---|
| channel | str |  |
| text | str |  |

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: chat (post)
- Safe: no
- Id: `skein_sample.steps.notify:notify`

### score

    Then score the check {check}

Score one readiness check.

| Parameter | Type | Description |
|---|---|---|
| check | str |  |

| Output | Type |
|---|---|
| value | int |

- Codes: 0 ok, 1 failed
- Drivers: model (score)
- Safe: yes
- Id: `skein_sample.steps.score:score`

### sum

    Then sum {values:json}

Sum the scores returned by the check passes.

| Parameter | Type | Description |
|---|---|---|
| values | json |  |

| Output | Type |
|---|---|
| total | int |

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein_sample.steps.sum:sum`

## Wait

### wait_duration

    Wait {d:duration}

Wait for the supplied duration.

| Parameter | Type | Description |
|---|---|---|
| d | duration |  |

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein_sample.steps.wait_duration:WaitDuration`

### wait_file

    Wait until {f} exists

Wait until the named file appears.

| Parameter | Type | Description |
|---|---|---|
| f | str |  |

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein_sample.steps.wait_file:wait_file`

### wait_for_approval

    Wait for approval from {user}

Ask a person to approve and wait for the answer.

| Parameter | Type | Description |
|---|---|---|
| user | str |  |

| Output | Type |
|---|---|
| approved_by | str |

- Codes: 0 ok, 1 failed, 2 rejected
- Drivers: chat (ask_approval, approval_state)
- Safe: yes
- Id: `skein_sample.steps.wait_for_approval:WaitForApproval`

## Watch

### watch_budget

    Watch the budget before each step

Stop the run when its token budget is used up.

Parameters: none

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein_sample.steps.watch_budget:watch_budget`

### watch_steps

    Watch every step

Log each completed step event.

Parameters: none

Outputs: none

- Codes: 0 ok, 1 failed
- Drivers: none
- Safe: yes
- Id: `skein_sample.steps.watch_steps:watch_steps`
