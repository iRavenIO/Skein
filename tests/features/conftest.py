from pathlib import Path

import pytest

from tests.features.support import copy_sample


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    return copy_sample(tmp_path)
