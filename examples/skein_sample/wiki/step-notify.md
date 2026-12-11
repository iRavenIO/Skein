# Step `notify`

`THEN notify the channel {channel} about {text}`

Post a notification about the named workflow failure.

## Parameters

| Name | Type | Description |
|---|---|---|
| `channel` | str | the channel to post in |
| `text` | str | what to tell it |

## Outputs

None.

## Codes

None besides 0 (ok) and 1 (failed).

## Drivers

- `chat`: `post`

Safe: no

Retry: the default for the step's safety

Timeout: 300 s

## Dry outputs

None.

## Examples

```gherkin
THEN notify the channel ops about the failed run
```

Package `skein-sample` · interface 0
