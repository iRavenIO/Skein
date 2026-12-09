# Driver `gitlab`

Merge requests of a GitLab project.

Package `skein-sample` · interface 0

## Capabilities

### `changed_files(mr: int) -> list[str]`

The paths a merge request changes.

- Flags: read-only
- A step that uses it is safe: yes

### `diff(mr: int) -> str`

The patch of a merge request.

- Flags: read-only
- A step that uses it is safe: yes

### `assign_reviewers(mr: int, users: list[str]) -> list[str]`

Assign users as reviewers and say who was assigned.

- Flags: idempotent
- A step that uses it is safe: yes

### `post_note(mr: int, text: str) -> str`

Write a note on a merge request and give its id.

- Flags: neither
- A step that uses it is safe: no

## Implementations

None in this package.

## Example fake script

```yaml
answers:
  changed_files: ["src/pay.py", "tests/test_pay.py"]
  diff: |
    --- a/src/pay.py
    +++ b/src/pay.py
    @@ -1 +1 @@
    -amount = 1
    +amount = 2
  assign_reviewers: ["platform-reviewer-1", "platform-reviewer-2"]
  post_note: "note-42"
```
