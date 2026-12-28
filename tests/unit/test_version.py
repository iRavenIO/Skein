import pytest

import skein
from skein.cli import main


def test_version() -> None:
    assert skein.__version__ == "0.11.3"


def test_version_prints_the_interface(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out == f"skein {skein.__version__} (interface {skein.INTERFACE})\n"
