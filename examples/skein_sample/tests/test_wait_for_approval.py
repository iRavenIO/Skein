"""The examples of the `wait_for_approval` step match its own pattern."""

from skein_sample.steps import wait_for_approval as module

from skein.sdk.loading import collect_steps
from skein.sdk.patterns import compile_pattern


def test_the_examples_match_the_pattern() -> None:
    [step] = [cls.to_def() for cls in collect_steps(module)]
    assert step.examples
    for example in step.examples:
        keyword, _, text = example.partition(" ")
        assert keyword == step.keyword.upper()
        assert compile_pattern(step.pattern).match(text) is not None
