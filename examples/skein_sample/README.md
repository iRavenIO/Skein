# Skein sample

This package contains driver contracts, scripted answers and five workflows.
It does not connect to real services: every driver is a fake that reads its
answers from `fixtures/`.

## Set up

From the Skein repository root:

```console
uv sync
source .venv/bin/activate
cd examples/skein_sample
skein check --strict
```

Run the commands below from `examples/skein_sample`. Its `skein.toml` binds
the fake drivers and the `[config]` values. Each run writes a folder under
`.runs/` and prints its path. `skein runs` lists them. Use the activated
environment rather than `uv run` here: this folder has its own
`pyproject.toml`, and `uv run` would create a second environment.

## The features

### route-new-mr

```console
skein run features/route-new-mr.feature --input repo=pet-shop --input mr_iid=42 \
  --input event=merge_request_event --input project=pet-shop
```

The trigger accepts the event, the model classifies the change as low risk,
and the run assigns reviewers and posts a comment. Path
`Main > Assign reviewers`, exit status 0.

Without `event` and `project` (or with another event) the run is skipped:
`Run skipped (exit status 0)`.

Add `--dry-run` to run only the read-only steps. The summary lists the two
lines that were not executed (`assign` and `comment`).

To take the approval path, bind a model that says "high" and a chat that has
not approved yet:

```console
skein run features/route-new-mr.feature --input repo=pet-shop --input mr_iid=42 \
  --input event=merge_request_event --input project=pet-shop \
  --driver model=fake:fixtures/model-high.yaml \
  --driver chat=fake:fixtures/chat-pending.yaml --wait exit
skein runs --status paused
skein resume --paused
```

The first command stops at `Wait for approval` with exit status 3. `resume`
uses the configured `fixtures/chat.yaml`, where the request is approved, so
the run continues to `Assign reviewers` and passes. Path
`Main > Ask for approval > Assign reviewers`.

### readiness

```console
skein run features/readiness.feature
```

Lists the three checks in `checks.yaml`, scores each one in its own frame and
sums the scores. The total is below 60, so the run goes to `Fix`. The judge
rejects the first fix and accepts the second. Path
`Main > Score one check > Score one check > Score one check > Fix > Fix`,
exit status 0.

### fix-loop

```console
skein run features/fix-loop.feature
```

The judge rejects the first fix, the loop runs `Main` again, and the second
fix is accepted. Path `Main > Main`, exit status 0.

### failure-demo

```console
skein run features/failure-demo.feature
```

`Fail with` fails the run on purpose. `On fail` sends it to
`Report the failure`, which posts the failed step to the team channel. The run
still fails: path `Main > Report the failure`, exit status 1.

### wait-demo

```console
skein run features/wait-demo.feature
```

Waits 2 seconds, printing a line at each check, then passes. Exit status 0.
Add `--wait exit` to pause instead (exit status 3). `skein resume --paused`
checks each paused run once: before the 2 seconds are over the run stays
paused, after that it passes.

Every driver and step has a page in the [wiki](wiki/Home.md).
