FEATURE: Test
  THEN work {input.a}
    AS [one]
  WAIT until the flag is set
    TIMEOUT 1 h
  THEN work {one.value}
    AS [two]
