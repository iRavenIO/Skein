# Step `classify`

`Then classify the risk of {diff:file} as {levels:list}`

Classify a patch into one of the supplied risk levels.

## Parameters

| Name | Type | Description |
|---|---|---|
| `diff` | file | the patch to read |
| `levels` | list | the allowed labels, lowest first |

## Outputs

| Name | Type |
|---|---|
| `risk` | str |
| `reason` | str |

## Codes

| Code | Name |
|---|---|
| 2 | high_risk |

## Drivers

- `model`: `classify`

Safe: yes

Retry: the default for the step's safety

Timeout: 300 s

## Dry outputs

None.

## Examples

```gherkin
Then classify the risk of {collect.diff} as low, medium, high
```

Package `skein-sample` · interface 0
