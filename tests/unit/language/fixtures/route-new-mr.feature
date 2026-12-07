# features/route-new-mr.feature
@needs:network:internal
Feature: Route new merge requests
  Sends each new merge request to the right reviewers.

  Background:
    Watch every step
    Watch the budget before each step
    On fail go to: Report the failure

  Scenario: Main
    When a merge request is opened in {input.repo}
    Then collect the changed files of {input.mr_iid}
      As: collect
      Retry 5 times every 10 s
    And classify the risk of {collect.diff} as low, medium, high
      On high_risk go to: Ask for approval
    Go to: Assign reviewers

  Scenario: Ask for approval
    Wait for approval from {config.owners.lead}
      Timeout 2 h
    Go to: Assign reviewers

  Scenario: Assign reviewers
    Then assign 2 reviewers from {config.gitlab.group}
    And comment {classify.reason} on {input.mr_iid}

  Scenario: Report the failure
    Then notify the channel {config.team.channel} about {run.failure.step}
