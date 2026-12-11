FEATURE: First route wins
  SCENARIO: Main
    THEN collect the changed files of 42
    AND classify the risk of {collect.diff} as low, medium, high
      ON [high_risk]
        GO to [Upper]
      ON [risk = high]
        GO to [Lower]

  SCENARIO: Upper
    THEN notify the channel upper about {classify.reason}
      AS [notify_upper]

  SCENARIO: Lower
    THEN notify the channel lower about {classify.reason}
      AS [notify_lower]
