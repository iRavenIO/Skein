Feature: First route wins
  Scenario: Main
    Then collect the changed files of 42
    And classify the risk of {collect.diff} as low, medium, high
      On high_risk go to: Upper
      On risk is high go to: Lower

  Scenario: Upper
    Then notify the channel upper about {classify.reason}
      As: notify_upper

  Scenario: Lower
    Then notify the channel lower about {classify.reason}
      As: notify_lower
