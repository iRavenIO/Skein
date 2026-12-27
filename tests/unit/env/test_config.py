from pathlib import Path

import pytest

from skein.env.config import config_duration, load_config


def test_documented_configuration(tmp_path: Path) -> None:
    doc = (Path(__file__).parents[3] / "docs/11-config-cli-api.md").read_text()
    example = doc.split("```toml\n", 1)[1].split("```", 1)[0]
    (tmp_path / "skein.toml").write_text(example)
    config = load_config(tmp_path)
    assert config.problems == ()
    assert config.step_sources == ("steps/", "skein-steps-review")
    assert config.config["owners"]["lead"] == "lead-reviewer"
    assert config.drivers["chat"].contract == "skein_sample.drivers:Chat"
    assert config.executors["local"].offers == ("network:internal",)
    assert config.step_overrides["classify"].timeout == 120
    assert config.inputs_env["event"] == "CI_PIPELINE_SOURCE"


def test_defaults_and_folder_source(tmp_path: Path) -> None:
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps").mkdir()
    config = load_config(tmp_path)
    assert not config.problems
    assert config.flows == "flows/" and config.store_url == "file://.runs"
    assert config.step_sources == ("steps/",)
    assert config.executors["local"].store == "direct"
    assert config.executors["local"].project == "mounted"


@pytest.mark.parametrize(
    "text",
    [
        "[skien]\n",
        "[skein]\nwait='later'\n",
        "[store]\nurl='s3://bucket'\n",
        "[executors.remote]\nstore='sync'\nproject='snapshot'\n",
        "[use]\nsteps=42\n",
        "[executors]\norder=['missing']\n",
        "[drivers.chat]\nuse='fake:answers.yaml'\n",
        "[skein]\nmax_output_bytes=false\n",
        "[steps.work]\nretry={attempts=0}\n",
        "[steps.work]\nretry={unsafe_ok='false', retry_on=['high_risk']}\n",
        "[config]\na=1\n'a.b'=2\n",
    ],
)
def test_config_problems_are_collected(tmp_path: Path, text: str) -> None:
    (tmp_path / "skein.toml").write_text(text)
    config = load_config(tmp_path)
    assert config.problems
    assert all(
        p.location is not None and p.location.file == str(tmp_path / "skein.toml") and p.hint
        for p in config.problems
    )


def test_missing_and_malformed_file(tmp_path: Path) -> None:
    assert load_config(tmp_path).problems[0].code == "C001"
    (tmp_path / "skein.toml").write_text("[broken")
    assert load_config(tmp_path).problems[0].code == "C001"


def test_executor_instances_overrides_and_dotted_config(tmp_path: Path) -> None:
    (tmp_path / "skein.toml").write_text("""
[executors]
order=["laptop", "gpu"]
[executors.laptop]
type="local"
[executors.gpu]
type="local"
offers=["gpu"]
options={cpu=2}
[executors.gpu.tags.gpu]
cpu=4
[steps.work]
needs=["gpu"]
default_needs=false
retry={attempts=5, delay="3s"}
[config]
"team.channel"="platform"
""")
    config = load_config(tmp_path)
    assert not config.problems
    assert config.executor_order == ("laptop", "gpu")
    assert config.executors["gpu"].tag_settings["gpu"] == {"cpu": 4}
    assert config.step_overrides["work"].default_needs is False
    retry = config.step_overrides["work"].retry
    assert retry is not None
    assert retry.attempts == 5
    assert config.config == {"team": {"channel": "platform"}}


@pytest.mark.parametrize("duration,seconds", [("500ms", 0.5), ("2m", 120), ("1 h", 3600)])
def test_config_duration(duration: str, seconds: float) -> None:
    assert config_duration(duration) == seconds


def test_a_file_that_is_not_utf_8_is_a_problem(tmp_path: Path) -> None:
    (tmp_path / "skein.toml").write_bytes(b"[project]\nname = '\xff'\n")
    assert [p.code for p in load_config(tmp_path).problems] == ["C001"]


def test_a_wrong_flows_value_is_reported_under_its_name(tmp_path: Path) -> None:
    (tmp_path / "skein.toml").write_text("[skein]\nflows = 1\n")
    (problem,) = load_config(tmp_path).problems
    assert problem.message == "skein.flows: must be a string"
    assert problem.location is not None and problem.location.line == 2
