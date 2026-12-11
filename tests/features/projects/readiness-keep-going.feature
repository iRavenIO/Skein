FEATURE: Readiness score, keep going
  SCENARIO: Main
    THEN list the checks in {config.checks_file}
    RUN [Score one check]
      AS [scores]

  SCENARIO OUTLINE: Score one check
    THEN score the check {check}
    RETURN {score.value}

    PER [check] IN {list_checks.checks}
