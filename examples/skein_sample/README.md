# Skein sample

This package contains driver contracts, scripted answers and five workflows.
It does not connect to real services.

From the Skein repository root:

```console
uv sync
uv run skein check examples/skein_sample/features --strict
uv run skein list steps
uv run skein plan examples/skein_sample/features/route-new-mr.feature --input repo=pet-shop --input mr_iid=42
```

`skein.toml` at the repository root selects this sample. The sample directory
also has its own configuration for use as a standalone project.

The sample assignment step targets merge request 42 and generates reviewer
names from its group parameter. The fixed-word fix and judge steps use scripted
sample data. They do not inspect the run context or modify a repository.

Workflow execution is added in stages 3–7. At stage 2 these commands plan only.
