# features/route-new-mr.feature
@needs:network:internal
FEATURE: Route new merge requests
  Sends each new merge request to the right reviewers.

  BACKGROUND:
    WATCH every step
    WATCH the budget before each step
    ON [failed]
      GO to [Report the failure]

  SCENARIO: Main
    START a merge request is opened in {input.repo}
    THEN collect the changed files of {input.mr_iid}
      AS [collect]
      RETRY 5 TIMES EVERY 10 s
    AND classify the risk of {collect.diff} as low, medium, high
      ON [high_risk]
        GO to [Ask for approval]
    GO to [Assign reviewers]

  SCENARIO: Ask for approval
    WAIT for approval from {config.owners.lead}
      TIMEOUT 2 h
    GO to [Assign reviewers]

  SCENARIO: Assign reviewers
    THEN assign 2 reviewers from {config.gitlab.group}
    AND comment {classify.reason} on {input.mr_iid}

  SCENARIO: Report the failure
    THEN notify the channel {config.team.channel} about {run.failure.step}
