"""The steps of the example: classify, answer, judge, send, open an issue, report."""

from skein import Result, given, then, when


@given("the help pages {pages:file}", outputs={"text": str})
def help_pages(ctx, pages):
    """Read the help pages."""
    return Result(0, outputs={"text": pages.read_text()})


@when(
    "{text} is classified as one of {labels:list}",
    drivers={"model_fast": ["choose"]},
    outputs={"label": str, "sure": bool},
)
def classify(ctx, text, labels):
    """Give the text one of the labels. It is not sure when none fits."""
    label = ctx.drivers.model_fast.choose(text, labels)
    return Result(0, outputs={"label": label, "sure": label != ""})


@when(
    "the answer to {question} is written and checked against {source}",
    drivers={"writer": ["write"], "judge": ["judge"]},
    using="[writer] writes and [judge] checks",
    outputs={"answer": str},
    codes={3: "rejected"},
)
def answer(ctx, question, source):
    """Write an answer with one model and let another one check it."""
    found = ctx.drivers.writer.write(question, source)
    kept = ctx.drivers.judge.judge(found, source)
    return Result(0 if kept else 3, outputs={"answer": found})


@then(
    "the mail {text} is sent to {to} with the subject {subject}",
    drivers={"post": ["send"]},
    outputs={"id": str},
    dry_outputs={"id": "dry-run"},
    once="{to}: {subject}",
)
def send_mail(ctx, text, to, subject):
    """Send a mail. Its natural key is who gets it and the subject."""
    return Result(0, outputs={"id": ctx.drivers.post.send("mail", to, subject, text)})


@then(
    "the issue {title} is opened",
    drivers={"post": ["send"]},
    outputs={"id": str},
    dry_outputs={"id": "dry-run"},
)
def open_issue(ctx, title, text):
    """Open an issue for a person; the doc string is its text."""
    return Result(0, outputs={"id": ctx.drivers.post.send("issue", "team", title, text)})


@then("the message {text} is posted to the channel {channel}", drivers={"post": ["send"]})
def post_message(ctx, text, channel):
    """Post a message to a channel."""
    ctx.drivers.post.send("message", channel, "", text)
    return Result(0)
