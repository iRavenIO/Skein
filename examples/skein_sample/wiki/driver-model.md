# Driver `model`

A chat model that classifies, scores, judges and proposes fixes.

Package `skein-sample` · interface 0

## Capabilities

### `classify(text: str, labels: list[str]) -> skein_sample.drivers.Classification`

Put a text into one of the given labels.

- Flags: read-only
- A step that uses it is safe: yes

### `score(check: str) -> skein_sample.drivers.Score`

Score one check.

- Flags: read-only
- A step that uses it is safe: yes

### `judge(text: str, rubric: str) -> skein_sample.drivers.Verdict`

Say whether a text meets a rubric.

- Flags: read-only
- A step that uses it is safe: yes

### `propose_fix(checks: list[str]) -> str`

Propose a patch for the failing checks.

- Flags: read-only
- A step that uses it is safe: yes

## Implementations

None in this package.

## Example fake script

```yaml
answers:
  classify:
    label: low
    reason: changes one amount
    tokens: 120
  score:
    $sequence:
      - {value: 8, tokens: 10}
      - {value: 5, tokens: 10}
      - {value: 9, tokens: 10}
  judge:
    $sequence:
      - {accepted: false, reason: another pass needed, tokens: 50}
      - {accepted: true, reason: checks pass, tokens: 50}
  propose_fix: "sample patch"
```
