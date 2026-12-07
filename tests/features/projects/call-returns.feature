Feature: A call returns
  Scenario: Main
    Run "Start"
    Then notify the channel main about back in Main
      As: after

  Scenario: Start
    Go to: Finish

  Scenario: Finish
    Then notify the channel finish about finishing
      As: finishing
