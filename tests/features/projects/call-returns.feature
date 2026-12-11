FEATURE: A call returns
  SCENARIO: Main
    RUN [Begin]
    THEN notify the channel main about back in Main
      AS [after]

  SCENARIO: Begin
    GO to [Finish]

  SCENARIO: Finish
    THEN notify the channel finish about finishing
      AS [finishing]
