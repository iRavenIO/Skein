# Workflows

| File | When | What it does |
|---|---|---|
| [ci.yml](ci.yml) | on a pull request, before a version is published, or by hand | `uv sync --frozen` and `make check`, on Python 3.11, 3.12 and 3.13 |
| [speed.yml](speed.yml) | on a pull request, or by hand | `make speed` on Python 3.12; the times are in the summary of the job, and no merge waits for it |
| [release.yml](release.yml) | on a tag such as `0.11.3` | runs `ci.yml`, builds the package, publishes it on PyPI, and makes a release on GitHub |

`make check` is in the [Makefile](../../Makefile). It runs the same checks on your machine.

A test whose answer does not depend on the speed of the machine belongs in `make check`. A test that measures time has the marker `speed` and runs only in `make speed`, so a slow runner holds no merge and no release.

## A release

1. Raise the version of each package that changed. The tag is the version in `pyproject.toml`, and write the change in the changelog.
2. Set the tag on `main` and push it.

[release.py](../release.py) builds the packages. A package with a compiled part is published as source only, and the install compiles it. The script stops when the tag is not the newest version of `CHANGELOG.md`. Before the upload it stops when PyPI has the same version of a package with other content. It also waits up to 45 minutes for packages of another Skein repository that these packages need, so the tags of several repositories can be pushed together. A version that is on PyPI with the same content is left alone, so a run that failed can be started again.

The job `release` comes last. It signs the files of `dist/` as built by this workflow, and makes the release of the tag with them, `SHA256SUMS` and the entry of the changelog.

The job `publish` runs in the environment `pypi`. It signs in to PyPI as this workflow, or with the secret `PYPI_TOKEN` when the repository has one.
