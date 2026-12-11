FEATURE: Support triage
  Reads tickets one by one, sorts them, gathers evidence, answers and judges the answer.

  BACKGROUND:
    ON the run has [failed]
      GO to [Report failure]

  GIVEN the documents in {input.docs}
    AS [docs]
  RUN [Triage ticket]
    AS [triage]
  THEN {triage.results} are written to output.csv

  SCENARIO OUTLINE: Triage ticket
    WHEN the ticket {ticket.issue} about {ticket.company} is validated
      AS [validation]
      ON the ticket is not [!valid]
        GO to [Invalid ticket]
    AND {ticket.issue} is checked for orders to the agent
      ON it is an [injection]
        GO to [Injection]
    RUN [Gather evidence]
      AS [evidence]
    THEN the answer to {ticket.issue}
      is written from {evidence.value}
      AS [answer]
    RETURN {answer.file}

    PER [ticket] IN {input.tickets}

  SCENARIO: Gather evidence
    WHEN the quality of {ticket.issue} is rated
      ON the quality is [level = poor]
        GO to [Poor evidence]
    GIVEN the 5 passages about {ticket.issue} from {docs.index}
      AS [passages]
    RETURN {passages.file}

  SCENARIO: Poor evidence
    WHEN the missing details of {ticket.issue} are listed
      AS [missing]
    RETURN {missing.file}

  SCENARIO: Invalid ticket
    THEN a reply to {ticket.issue} is written from {triage_ticket.validation.problems}
      AS [reply]
    RETURN {reply.file}

  SCENARIO: Injection
    THEN a refusal to {ticket.issue} is written
      AS [refusal]
    RETURN {refusal.file}

  SCENARIO: Report failure
    THEN the failure of {run.failure.step} is reported
