"""Connecteur Claude Code : commande, environnement et erreurs (processus simulé)."""

import json
import subprocess

import pytest

from app.profile.cv_reader import read_cv
from app.profile.llm import LlmError, LlmNotConfiguredError, LlmQuotaError, LlmUnavailableError
from app.profile.llm_claude_code import ClaudeCodeProfileLlm, find_claude, subscription_env
from tests.test_llm_providers import llm_cv_json

CV = read_cv("cv.txt", b"Alex Durand\nPython, SQL")


@pytest.fixture
def executable(tmp_path):
    path = tmp_path / "claude.exe"
    path.touch()
    return str(path)


def fake_run(stdout="", returncode=0, stderr="", calls=None):
    def run(command, **kwargs):
        if calls is not None:
            calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, returncode, stdout, stderr)

    return run


def test_extracts_cv_without_tools_nor_api_key(executable, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ne-doit-pas-servir")
    calls = []
    stdout = json.dumps({"is_error": False, "structured_output": json.loads(llm_cv_json())})
    llm = ClaudeCodeProfileLlm(executable, run=fake_run(stdout, calls=calls))

    assert llm.extract(CV).identity.first_name == "Alex"

    command, kwargs = calls[0]
    assert command[command.index("--tools") + 1] == ""
    assert "--model" not in command
    assert "ANTHROPIC_API_KEY" not in kwargs["env"]
    assert "Alex Durand" in kwargs["input"]
    assert not any("Alex Durand" in part for part in command)
    assert sum(len(part) + 3 for part in command) < 32_000  # limite de Windows


@pytest.mark.parametrize(
    ("data", "error"),
    [
        ({"is_error": True, "result": "You've hit your session limit"}, LlmQuotaError),
        ({"is_error": True, "api_error_status": 429, "result": "x"}, LlmQuotaError),
        ({"is_error": True, "result": "Not logged in · Please run /login"}, LlmNotConfiguredError),
        ({"is_error": False, "result": "sans JSON"}, LlmError),
    ],
)
def test_errors_allow_fallback(executable, data, error):
    llm = ClaudeCodeProfileLlm(executable, run=fake_run(json.dumps(data), returncode=1))
    with pytest.raises(error):
        llm.extract(CV)


def test_timeout_is_unavailable(executable):
    def run(command, **kwargs):
        raise subprocess.TimeoutExpired(command, 1)

    with pytest.raises(LlmUnavailableError):
        ClaudeCodeProfileLlm(executable, run=run).extract(CV)


def test_subscription_env_keeps_only_needed_claude_variables():
    env = {"PATH": "x", "ANTHROPIC_API_KEY": "k", "CLAUDECODE": "1", "CLAUDE_CONFIG_DIR": "d"}
    assert subscription_env(env) == {"PATH": "x", "CLAUDE_CONFIG_DIR": "d"}


def test_find_claude_uses_latest_vscode_extension(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert find_claude(home=tmp_path) is None
    for version in ("2.1.99", "2.1.346"):
        folder = tmp_path / f".vscode/extensions/anthropic.claude-code-{version}-win32-x64"
        binary = folder / "resources/native-binary/claude.exe"
        binary.parent.mkdir(parents=True)
        binary.touch()
    assert "2.1.346" in find_claude(home=tmp_path)
    with pytest.raises(LlmNotConfiguredError):
        ClaudeCodeProfileLlm(str(tmp_path / "absent"))
