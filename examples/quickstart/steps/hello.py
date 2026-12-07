from skein import Result, then


@then("greet {name}", outputs={"greeting": str})
def greet(ctx, name):
    """Say hello to someone."""
    ctx.log.info("greeting %s", name)
    return Result(0, outputs={"greeting": f"Hello, {name}!"})
