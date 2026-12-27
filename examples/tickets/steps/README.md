# tickets/steps

`desk_steps.py` has the steps of the ticket example. They use the drivers of [`desk.py`](../desk.py).

| Step | What it does |
|---|---|
| `help_pages` | reads the help pages |
| `classify` | gives a ticket a label, and says whether it is sure |
| `answer` | writes an answer with one model and checks it with another (`using`); code 3 is `rejected` |
| `send_mail` | sends a mail; its natural key is `{to}: {subject}` (`once`) |
| `open_issue` | opens an issue for a person |
| `post_message` | posts a message to a channel |

## Test

```console
uv run pytest tests/features/test_v070_example.py -q
```
