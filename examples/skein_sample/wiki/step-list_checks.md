# Step `list_checks`

`Then list the checks in {f:file}`

Read a YAML list of checks.

## Parameters

| Name | Type | Description |
|---|---|---|
| `f` | file | the YAML file that lists the checks |

## Outputs

| Name | Type |
|---|---|
| `checks` | list[str] |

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
Then list the checks in checks.yaml
```

Package `skein-sample` · interface 0
