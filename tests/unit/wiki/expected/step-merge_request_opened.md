# Step `merge_request_opened`

`START a merge request is opened in {repo}`

Match a pipeline for a newly opened merge request.

## Parameters

| Name | Type | Description |
|---|---|---|
| `repo` | str | the repository path, for example group/app |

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
START a merge request is opened in group/app
```

Package `skein-sample` · interface 0
