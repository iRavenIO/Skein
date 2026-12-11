# Step `watch_budget`

`WATCH the budget before each step`

Stop the run when its token budget is used up.

## Parameters

None.

## Outputs

None.

## Codes

None besides 0 (ok) and 1 (failed).

## Drivers

None.

Safe: yes

Retry: the default for the step's safety

Timeout: 60 s

## Dry outputs

None.

## Examples

```gherkin
WATCH the budget before each step
```

Package `skein-sample` · interface 0
