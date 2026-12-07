Feature: Fix loop
  Scenario: Main
    Then fix the failing checks
    And judge the fix with the rubric
      """
      Pass if every check passes.
      """
      On rejected go to: Main, at most 3 times
