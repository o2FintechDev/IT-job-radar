"""Lecture des fichiers robots.txt (RFC 9309).

Le module standard urllib.robotparser ignore les jokers (« /*?* ») et applique la première
règle trouvée au lieu de la plus précise : il se trompe sur plusieurs sites carrière.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import quote, unquote, urlsplit


def _normalize(path: str) -> str:
    """Même écriture pour « /d'offres » et « /d%27offres »."""
    return quote(unquote(path), safe="/*$?=&:,;+@!()~")


def _pattern(rule: str) -> re.Pattern[str]:
    anchored = rule.endswith("$")
    parts = _normalize(rule.removesuffix("$")).split("*")
    return re.compile(".*".join(map(re.escape, parts)) + ("$" if anchored else ""))


@dataclass
class _Group:
    agents: list[str] = field(default_factory=list)
    # (autorisé, longueur de la règle, motif)
    rules: list[tuple[bool, int, re.Pattern[str]]] = field(default_factory=list)


class RobotRules:
    def __init__(self, text: str = "") -> None:
        self._groups: list[_Group] = []
        for line in text.splitlines():
            name, separator, value = line.partition("#")[0].partition(":")
            name, value = name.strip().lower(), value.strip()
            if not separator:
                continue
            if name == "user-agent":
                if not self._groups or self._groups[-1].rules:
                    self._groups.append(_Group())
                self._groups[-1].agents.append(value.lower())
            elif name in ("allow", "disallow") and value and self._groups:
                rule = (name == "allow", len(value), _pattern(value))
                self._groups[-1].rules.append(rule)

    def allows(self, url: str, user_agent: str) -> bool:
        """La règle la plus longue l'emporte ; à égalité, l'autorisation."""
        product = user_agent.split("/")[0].lower()
        groups = [g for g in self._groups if product in g.agents]
        groups = groups or [g for g in self._groups if "*" in g.agents]
        parts = urlsplit(url)
        path = _normalize((parts.path or "/") + (f"?{parts.query}" if parts.query else ""))
        matches = [
            (length, allowed)
            for group in groups
            for allowed, length, pattern in group.rules
            if pattern.match(path)
        ]
        return max(matches)[1] if matches else True
