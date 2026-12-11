FEATURE: Readiness score

  SCENARIO: Main
    THEN list the checks in {config.checks_file}
    RUN [Score one check]
      AS [scores]
    THEN sum {scores.results}
      ON [total < 60]
        GO to [Fix]

  SCENARIO OUTLINE: Score one check
    THEN score the check {check}
    RETURN {score.value}

    PER [check] IN {list_checks.checks}
      STOP ON FAILURE

  SCENARIO: Fix
    THEN fix the failing checks
      AS [fix_patch]
    AND judge the fix with the rubric
      """
      Pass if every failing check passes and none was removed.
      """
      ON [rejected]
        GO to [Fix] AT MOST 3 TIMES
