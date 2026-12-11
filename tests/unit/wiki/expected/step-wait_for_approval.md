# Step `wait_for_approval`

`WAIT for approval from {user}`

Ask a person to approve and wait for the answer.

## Parameters

| Name | Type | Description |
|---|---|---|
| `user` | str | the person who must approve |

## Outputs

| Name | Type |
|---|---|
| `approved_by` | str |

## Codes

| Code | Name |
|---|---|
| 2 | rejected |

## Drivers

- `chat`: `ask_approval`, `approval_state`

Safe: yes

Retry: the default for the step's safety

Timeout: 3600 s

## Dry outputs

```json
{"approved_by": "sample-reviewer"}
```

## Examples

```gherkin
WAIT for approval from lead
```

Package `skein-sample` · interface 0
