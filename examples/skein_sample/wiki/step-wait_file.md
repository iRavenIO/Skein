# Step `wait_file`

`WAIT until {f} exists`

Wait until the named file appears.

## Parameters

| Name | Type | Description |
|---|---|---|
| `f` | str | the path of the file |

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
WAIT until ready.txt exists
```

Package `skein-sample` · interface 0
