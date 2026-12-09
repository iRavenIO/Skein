# Driver `chat`

A chat service that posts messages and asks for approval.

Package `skein-sample` · interface 0

## Capabilities

### `post(channel: str, text: str) -> str`

Post a message in a channel and give its id.

- Flags: neither
- A step that uses it is safe: no

### `ask_approval(user: str, key: str) -> str`

Ask a person to approve; the key makes a repeat call harmless.

- Flags: idempotent
- A step that uses it is safe: yes

### `approval_state(key: str) -> str`

Say whether the approval is pending, approved or rejected.

- Flags: read-only
- A step that uses it is safe: yes

## Implementations

None in this package.

## Example fake script

```yaml
answers:
  post: "message-1"
  ask_approval: "request-1"
  approval_state: approved
```
