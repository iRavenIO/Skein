# Step `judge`

`THEN judge the fix with the rubric`

Judge the scripted sample fix against the doc-string rubric.

## Parameters

None.

## Outputs

| Name | Type |
|---|---|
| `reason` | str |

## Codes

| Code | Name |
|---|---|
| 2 | rejected |

## Drivers

- `model`: `judge`

Safe: yes

Retry: the default for the step's safety

Timeout: 300 s

## Dry outputs

None.

## Examples

```gherkin
THEN judge the fix with the rubric
```

Package `skein-sample` · interface 0
