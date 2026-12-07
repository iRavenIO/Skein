Feature: Readiness score

  Scenario: Main
    Then list the checks in {config.checks_file}
    Each check in {list_checks.checks} run "Score one check"
      As: scores
    Then sum {scores.results}
      On total < 60 go to: Fix

  Scenario: Score one check
    Then score the check {each.check}
    Return {score.value}

  Scenario: Fix
    Then fix the failing checks
      As: fix_patch
    And judge the fix with the rubric
      """
      Pass if every failing check passes and none was removed.
      """
      On rejected go to: Fix, at most 3 times
