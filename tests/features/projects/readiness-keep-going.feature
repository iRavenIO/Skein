Feature: Readiness score, keep going
  Scenario: Main
    Then list the checks in {config.checks_file}
    Each check in {list_checks.checks} run "Score one check"
      As: scores
      Keep going

  Scenario: Score one check
    Then score the check {each.check}
    Return {score.value}
