"""Run folders made by an older skein (`tests/data/run-<version>`), copied to a new place."""

import json
import shutil
from pathlib import Path

from skein import Skein
from skein.cli import main
from skein.model.plan import Plan, plan_hash
from skein.model.serialize import from_json

DATA = Path(__file__).resolve().parents[1] / "data"


def copy_project(version: str, to: Path) -> Path:
    """The project of `tests/data/run-<version>` in the folder `to`, with its runs in
    `runs/`, which is its run store. The run records name the feature, the project steps (by
    a hash of their path) and the project by absolute path: they are rewritten to the new
    place. Then the project is migrated, as its owner does; the runs stay as they are."""
    root = to.resolve() / "project"
    shutil.copytree(DATA / f"run-{version}/project", root)
    config = root / "skein.toml"
    config.write_text(config.read_text() + '\n[store]\nurl = "file://runs"\n')
    sk = Skein(root)
    new_ids = {step.name: step.id for step in sk.registry.sources.all()}
    for folder in sorted((root / "runs").iterdir()):
        _move(folder, root, new_ids)
    assert main(["migrate", "flow", str(root)]) == 0  # the step from an older version to 0.6.0
    return root


def _move(folder: Path, root: Path, new_ids: dict[str, str]) -> None:
    feature = json.loads((folder / "run.json").read_text())["feature"]
    old_root = feature.split("/features/")[0]
    lines = json.loads((folder / "plan.json").read_text())["lines"]
    renames = {
        line["step_id"]: new_ids[line["step_id"].split(":")[1]] for line in lines if line["step_id"]
    }
    for name in ("run.json", "plan.json", "journal.jsonl"):
        file = folder / name
        text = file.read_text().replace(old_root, str(root))
        for before, after in renames.items():
            text = text.replace(before, after)
        file.write_text(text)
    # The plan hash covers the feature's path: the hash the older version would write here.
    moved = plan_hash(from_json(Plan, json.loads((folder / "plan.json").read_text())))
    records = [json.loads(line) for line in (folder / "journal.jsonl").read_text().splitlines()]
    records[0]["plan_hash"] = moved
    (folder / "journal.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))


def run_with_status(root: Path, status: str) -> str:
    """The id of the run of the copied project with this status."""
    for folder in sorted((root / "runs").iterdir()):
        if json.loads((folder / "run.json").read_text())["status"] == status:
            return folder.name
    raise LookupError(status)
