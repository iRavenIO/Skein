from skein import Result, then


@then("ask {question}", drivers={"model": ["ask"]}, outputs={"text": str})
def ask(ctx, question):
    """Ask the model."""
    return Result(0, outputs={"text": ctx.drivers.model.ask(question)})


@then("shout {text}", outputs={"text": str})
def shout(ctx, text):
    """Upper-case a text."""
    return Result(0, outputs={"text": text.upper()})
