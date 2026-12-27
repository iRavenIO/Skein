from pathlib import Path

from skein_sample.drivers import Chat, GitLab, Model

from skein.testing import contract_suite, fake

FIXTURES = Path(__file__).parents[2] / "examples/skein_sample/fixtures"

TestGitLab = contract_suite(GitLab, lambda: fake(GitLab, from_yaml=FIXTURES / "gitlab.yaml"))
TestModel = contract_suite(Model, lambda: fake(Model, from_yaml=FIXTURES / "model.yaml"))
TestChat = contract_suite(Chat, lambda: fake(Chat, from_yaml=FIXTURES / "chat.yaml"))
