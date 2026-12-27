"""Steps for the pictures of the command line: each does one small thing, the same each time."""

from pathlib import Path

from skein import Result, given, otherwise, start, then, wait, when


@start("an order for {what} comes in", params={"what": "what the flow packs"})
def order(ctx, what, asked: str = ""):
    """Only for what is asked for."""
    return Result(0) if asked == what else Result.skip(f"the order is for {asked!r}")


@given("the orders of {file:file}", outputs={"count": int, "names": list})
def orders(ctx, file):
    """Read one name from each line."""
    names = file.read_text().split()
    print(f"read {len(names)} orders")
    return Result(0, outputs={"count": len(names), "names": names})


@when("the total of {count:int} orders is made", outputs={"total": int}, codes={3: "large"})
def total(ctx, count):
    """Ten for each order."""
    return Result(3 if count > 5 else 0, outputs={"total": count * 10})


@then("the letter to {name} is written", outputs={"letter": str})
def letter(ctx, name):
    """Write one letter."""
    if name == "nobody":
        return Result.fail("nobody has no address")
    if name == "broken":
        raise RuntimeError("the printer has no paper")
    if name == "slow":
        ctx.log.info("this one takes a moment")
    return Result(0, outputs={"letter": f"Dear {name}"})


@then(
    "the parcel to {name} is sent",
    outputs={"parcel": str},
    dry_outputs={"parcel": "none"},
    once="{name}",
    drivers={"post": ["send"]},
)
def parcel(ctx, name):
    """Send a parcel. It is not safe to do it twice."""
    return Result(0, outputs={"parcel": ctx.drivers.post.send(name, "a parcel")})


@otherwise("the letter is written by hand", outputs={"letter": str})
def by_hand(ctx):
    """A person writes it."""
    return Result(0, outputs={"letter": "by hand"})


@wait("until {name} says yes in {file}", poll="1 h", timeout="2 days", outputs={"answer": str})
def says_yes(ctx, name, file):
    """The answer is in a file."""
    path = Path(file)
    if not path.exists():
        return False
    return Result(0, outputs={"answer": path.read_text().strip()})
