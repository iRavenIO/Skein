# Step `fix`

`THEN fix the failing checks`

Write the model's scripted sample fix.

## Parameters

None.

## Outputs

| Name | Type |
|---|---|
| `patch` | File |

## Codes

None besides 0 (ok) and 1 (failed).

## Drivers

- `model`: `propose_fix`

Safe: yes

Retry: the default for the step's safety

Timeout: 300 s

## Dry outputs

None.

## Examples

```gherkin
THEN fix the failing checks
```

Package `skein-sample` · interface 0
