# Step `comment`

`Then comment {text} on {mr:int}`

Post a note on a merge request.

## Parameters

| Name | Type | Description |
|---|---|---|
| `text` | str | what the note says |
| `mr` | int | the merge request number |

## Outputs

None.

## Codes

None besides 0 (ok) and 1 (failed).

## Drivers

- `gitlab`: `post_note`

Safe: no

Retry: the default for the step's safety

Timeout: 300 s

## Dry outputs

None.

## Examples

```gherkin
Then comment looks good on 42
```

Package `skein-sample` · interface 0
