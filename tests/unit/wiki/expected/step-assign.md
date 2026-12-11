# Step `assign`

`THEN assign {n:int} reviewers from {group}`

Assign generated sample reviewers to merge request 42.

## Parameters

| Name | Type | Description |
|---|---|---|
| `n` | int | how many reviewers to assign |
| `group` | str | the group the reviewers come from |

## Outputs

| Name | Type |
|---|---|
| `reviewers` | list[str] |

## Codes

None besides 0 (ok) and 1 (failed).

## Drivers

- `gitlab`: `assign_reviewers`

Safe: yes

Retry: the default for the step's safety

Timeout: 300 s

## Dry outputs

```json
{"reviewers": ["sample-reviewer"]}
```

## Examples

```gherkin
THEN assign 2 reviewers from platform
```

Package `skein-sample` · interface 0
