# Step `score`

`Then score the check {check}`

Score one readiness check.

## Parameters

| Name | Type | Description |
|---|---|---|
| `check` | str | the check to score |

## Outputs

| Name | Type |
|---|---|
| `value` | int |

## Codes

None besides 0 (ok) and 1 (failed).

## Drivers

- `model`: `score`

Safe: yes

Retry: the default for the step's safety

Timeout: 300 s

## Dry outputs

None.

## Examples

```gherkin
Then score the check tests
```

Package `skein-sample` · interface 0
