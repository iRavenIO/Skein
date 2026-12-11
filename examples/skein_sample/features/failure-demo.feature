FEATURE: Failure demo
  BACKGROUND:
    ON [failed]
      GO to [Report the failure]
  SCENARIO: Main
    FAIL with "sample failure"
  SCENARIO: Report the failure
    THEN notify the channel {config.team.channel} about {run.failure.step}
