@needs:network:internal
Feature: Route new merge requests, until stage 7
  The sample feature without its When line, and with a Then step in place of the
  Wait line. T7.5 switches row 2 back to the real feature.

  Background:
    Watch every step
    Watch the budget before each step
    On fail go to: Report the failure

  Scenario: Main
    Then collect the changed files of {input.mr_iid}
      As: collect
      Retry 5 times every 10 s
    And classify the risk of {collect.diff} as low, medium, high
      On high_risk go to: Ask for approval
    Go to: Assign reviewers

  Scenario: Ask for approval
    Then notify the channel {config.owners.lead} about approval needed
      As: ask
    Go to: Assign reviewers

  Scenario: Assign reviewers
    Then assign 2 reviewers from {config.gitlab.group}
    And comment {classify.reason} on {input.mr_iid}

  Scenario: Report the failure
    Then notify the channel {config.team.channel} about {run.failure.step}
