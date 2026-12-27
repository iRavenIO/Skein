"""Steps whose words are long, for the pictures of `tests/look/pictures.py`."""

from skein import Result, given, then, when


@given("the parcel {number:int} is on the table", outputs={"parcel": int})
def on_table(ctx, number):
    """Take one parcel."""
    return Result(0, outputs={"parcel": number})


@when("the parcel {number:int} is weighed", outputs={"grams": int})
def weighed(ctx, number):
    """Find its weight."""
    return Result(0, outputs={"grams": number * 100})


@then("the parcel {number:int} has its label")
def labelled(ctx, number):
    """Print the label."""
    return Result(0)


@then(
    "the parcels of the winter sale are packed in brown paper with a card in eac"
    "h of them, and stand in the hall beside the door where the driver sees them"
)
def ready(ctx):
    """Its sentence has 150 letters."""
    return Result(0)


@then("the driver has the parcels")
def driver(ctx):
    """It fails with a reason of three sentences."""
    return Result.fail(
        "The driver did not take the parcels. Two of them have no label, and one is open. "
        "The office is closed until Monday, so nobody can print a label today."
    )
