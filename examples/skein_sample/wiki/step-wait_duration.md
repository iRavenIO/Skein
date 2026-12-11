# Step `wait_duration`

`WAIT {d:duration}`

Wait for the supplied duration.

## Parameters

| Name | Type | Description |
|---|---|---|
| `d` | duration | how long to wait |

## Outputs

None.

## Codes

None besides 0 (ok) and 1 (failed).

## Drivers

None.

Safe: yes

Retry: the default for the step's safety

Timeout: 3600 s

## Dry outputs

None.

## Examples

```gherkin
WAIT 2s
```

Package `skein-sample` · interface 0
