# Sample fixtures

The scripted answers of the fake drivers of the [Skein sample](../README.md). No sample run calls a real service.

## Contents

| File | What it holds |
|---|---|
| `gitlab.yaml` | Answers of the `gitlab` binding. |
| `model.yaml` | Answers of `model`: low risk; `$sequence` gives one answer per call. |
| `model-high.yaml` | `classify` says high, to take the approval path. |
| `chat.yaml` | `chat`: the approval is `approved`. |
| `chat-pending.yaml` | `chat`: the approval is `pending`. |

## Use

[skein.toml](../skein.toml) binds `gitlab.yaml`, `model.yaml` and `chat.yaml`. Another file replaces one for a run. From `examples/skein_sample`:

```console
skein run flows/route-new-mr.skein --input repo=pet-shop --input mr_iid=42 \
  --input event=merge_request_event --input project=pet-shop \
  --driver model=fake:fixtures/model-high.yaml \
  --driver chat=fake:fixtures/chat-pending.yaml --wait exit
```

The run pauses at the approval, with exit status 3.

## Dependencies

- The contracts in [skein_sample/drivers.py](../skein_sample/drivers.py): each key under `answers` is a capability name.
- The sample flows, and tests that copy the sample project.

## Rules

- No secrets and no real data.
- An answer must fit the return type of its capability.

## Test

```console
uv run pytest tests/contract -q
```
