# Step `sum`

`Then sum {values:json}`

Sum the scores returned by the check passes.

## Parameters

| Name | Type | Description |
|---|---|---|
| `values` | json | a JSON list of whole numbers |

## Outputs

| Name | Type |
|---|---|
| `total` | int |

## Codes

None besides 0 (ok) and 1 (failed).

## Drivers

None.

Safe: yes

Retry: the default for the step's safety

Timeout: 300 s

## Dry outputs

None.

## Examples

```gherkin
Then sum [1, 2, 3]
```

Package `skein-sample` · interface 0
