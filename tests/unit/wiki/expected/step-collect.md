# Step `collect`

`Then collect the changed files of {mr:int}`

Collect changed paths and the merge request patch.

## Parameters

| Name | Type | Description |
|---|---|---|
| `mr` | int | the merge request number |

## Outputs

| Name | Type |
|---|---|
| `files` | list[str] |
| `diff` | File |

## Codes

None besides 0 (ok) and 1 (failed).

## Drivers

- `gitlab`: `changed_files`, `diff`

Safe: yes

Retry: the default for the step's safety

Timeout: 300 s

## Dry outputs

None.

## Examples

```gherkin
Then collect the changed files of 42
```

Package `skein-sample` · interface 0
