# Step `checklist`

`THEN post the checklist on {mr:int}`

Post a checklist from a data table (columns item and state) on a merge request.

## Parameters

| Name | Type | Description |
|---|---|---|
| `mr` | int | the merge request number |

## Outputs

| Name | Type |
|---|---|
| `items` | int |

## Codes

None besides 0 (ok) and 1 (failed).

## Drivers

- `gitlab`: `post_note`

Safe: no

Takes a data table: yes

Retry: the default for the step's safety

Timeout: 300 s

## Dry outputs

```json
{"items": 0}
```

## Examples

```gherkin
THEN post the checklist on 42
```

Package `skein-sample` · interface 0
