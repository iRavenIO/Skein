FEATURE: Fix loop
  SCENARIO: Main
    THEN fix the failing checks
    AND judge the fix with the rubric
      """
      Pass if every check passes.
      """
      ON [rejected]
        GO to [Main] AT MOST 3 TIMES
