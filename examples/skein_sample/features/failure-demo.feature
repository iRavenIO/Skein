Feature: Failure demo
  Background:
    On fail go to: Report the failure
  Scenario: Main
    Fail with "sample failure"
  Scenario: Report the failure
    Then notify the channel {config.team.channel} about {run.failure.step}
