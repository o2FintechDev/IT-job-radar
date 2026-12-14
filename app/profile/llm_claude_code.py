"""Claude via Claude Code (`claude -p`), avec l'abonnement de l'utilisateur.

Réservé à un usage personnel, sur le PC où l'utilisateur est connecté à Claude Code :
Anthropic n'autorise pas à faire passer les requêtes d'autres personnes par un
abonnement. Les appels comptent dans les limites du forfait, pas dans une facture API.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.profile.llm import LlmError, LlmNotConfiguredError, LlmQuotaError, LlmUnavailableError
from app.profile.llm_providers import JsonSchemaProfileLlm

# Variables Claude conservées ; les autres (clés API, session Claude Code en cours) sont
# retirées : avec ANTHROPIC_API_KEY, `claude -p` facturerait l'API au lieu du forfait.
KEPT_ENV = {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_GIT_BASH_PATH"}
_LIMIT = re.compile(r"\blimit\b|rate.?limit|quota", re.IGNORECASE)
_LOGIN = re.compile(r"/login|not logged in|authenticat|oauth", re.IGNORECASE)


def _version(path: Path) -> tuple[int, ...]:
    match = re.search(r"claude-code-(\d+)\.(\d+)\.(\d+)", str(path))
    return tuple(int(part) for part in match.groups()) if match else ()


def find_claude(configured: str = "", home: Path | None = None) -> str | None:
    """Chemin configuré, sinon PATH, installation native, puis extension VS Code."""
    if configured:
        return configured if Path(configured).is_file() else None
    if found := shutil.which("claude"):
        return found
    home = home or Path.home()
    for name in ("claude.exe", "claude"):
        if (native := home / ".local" / "bin" / name).is_file():
            return str(native)
    pattern = "anthropic.claude-code-*/resources/native-binary/claude*"
    bundled = [p for p in (home / ".vscode" / "extensions").glob(pattern) if p.is_file()]
    return str(max(bundled, key=_version)) if bundled else None


def subscription_env(environ: dict[str, str]) -> dict[str, str]:
    return {
        key: value
        for key, value in environ.items()
        if key.upper() in KEPT_ENV or not key.upper().startswith(("ANTHROPIC_", "CLAUDE"))
    }


class ClaudeCodeProfileLlm(JsonSchemaProfileLlm):
    name = "claude_code"

    def __init__(
        self,
        path: str = "",
        model: str = "",
        timeout: float = 300.0,
        run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    ) -> None:
        executable = find_claude(path)
        if executable is None:
            raise LlmNotConfiguredError(
                "Claude Code introuvable : lance l'API sur le PC (hors Docker) ou renseigne "
                "CLAUDE_CODE_PATH."
            )
        self.executable = executable
        self.model = model
        self.timeout = timeout
        self._run = run

    def command(self, system: str, schema: dict[str, Any]) -> list[str]:
        command = [
            self.executable,
            "-p",
            # Ni outils, ni serveurs MCP, ni réglages personnels : le CV est un contenu
            # externe, il ne doit pouvoir déclencher aucune action.
            "--safe-mode",
            "--strict-mcp-config",
            "--tools",
            "",
            "--no-session-persistence",
            "--effort",
            "medium",
            "--system-prompt",
            system,
            "--output-format",
            "json",
            "--json-schema",
            json.dumps(schema, ensure_ascii=False),
        ]
        return [*command, "--model", self.model] if self.model else command

    def generate(self, system: str, user: str, schema: dict[str, Any]) -> str:
        try:
            done = self._run(
                self.command(system, schema),
                input=user,  # par l'entrée standard : le CV n'apparaît pas dans la commande
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout,
                cwd=tempfile.gettempdir(),
                env=subscription_env(dict(os.environ)),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise LlmUnavailableError("Claude Code n'a pas répondu à temps.") from exc
        except OSError as exc:
            raise LlmUnavailableError("Impossible de lancer Claude Code.") from exc

        try:
            data = json.loads(done.stdout)
        except json.JSONDecodeError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        output = data.get("structured_output")
        if done.returncode == 0 and not data.get("is_error") and output is not None:
            return json.dumps(output, ensure_ascii=False)

        message = str(data.get("result") or done.stderr or "")
        if _LOGIN.search(message):
            raise LlmNotConfiguredError("Claude Code n'est pas connecté : lance /login.")
        if data.get("api_error_status") == 429 or _LIMIT.search(message):
            raise LlmQuotaError("Limite d'utilisation du forfait Claude atteinte.")
        raise LlmError("Claude Code n'a pas renvoyé de réponse exploitable.")
