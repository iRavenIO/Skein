"""`scripts/compare_speed.py`: each side runs its own code with its own entry points."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_a_copy_has_its_own_entry_points(tmp_path: Path) -> None:
    make = (
        f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r})\n"
        "from pathlib import Path\n"
        "import compare_speed\n"
        f"compare_speed.copy(Path({str(tmp_path / 'now')!r}))\n"
    )
    subprocess.run([sys.executable, "-B", "-c", make], check=True, timeout=60)
    look = (
        "import skein\n"
        "from importlib.metadata import distribution, entry_points\n"
        "print(skein.__file__)\n"
        "print(distribution('skein-core')._path)\n"
        "print(*sorted(e.name for e in entry_points(group='skein.executors')))\n"
    )
    env = {"PYTHONPATH": str(tmp_path / "now/src")}
    done = subprocess.run(
        [sys.executable, "-c", look], env=env, capture_output=True, text=True, check=True
    )
    file, info, names = done.stdout.splitlines()
    assert Path(file).is_relative_to(tmp_path) and Path(info).is_relative_to(tmp_path)
    assert names == "inline local remote-test"
