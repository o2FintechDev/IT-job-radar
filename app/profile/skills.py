"""Référentiel des compétences (data/skills.yaml) : reconnaissance et suggestions."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

SKILLS_FILE = Path(__file__).resolve().parents[2] / "data" / "skills.yaml"

# Termes trop courants pour être reconnus dans un texte libre (« c'est », « go »,
# « tableau », « access »...). Ils restent reconnus quand ils sont saisis seuls.
AMBIGUOUS_TERMS = frozenset(
    {
        "c", "r", "go", "ad", "api", "rest", "node", "vue", "notebook", "shell", "sh",
        "agile", "access", "word", "tableau", "spring", "safe", "ml", "soc", "ssi", "iac",
        "rails", "mongo", "express", "lambda", "s3", "ec2", "dart", "lan", "wan", "dns",
        "dhcp", "routage", "teams", "exchange", "jpa", "gradle", "ts", "js", "tcd", "ruby",
        "swift", "scala", "kafka", "ansible", "looker", "qlik", "hive",
    }
)  # fmt: skip


def skill_key(name: str | None) -> str:
    """Clé de comparaison : sans accents, minuscules, en gardant + # . / (C++, .NET, CI/CD)."""
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^a-z0-9+#./]+", " ", text).split()).rstrip("./")


@dataclass(frozen=True)
class SkillRef:
    name: str
    category: str
    aliases: tuple[str, ...] = ()
    related: tuple[str, ...] = ()
    patterns: tuple[str, ...] = field(default=(), compare=False)


class SkillCatalog:
    def __init__(self, skills: list[SkillRef]) -> None:
        self.skills = skills
        self._by_key: dict[str, SkillRef] = {}
        for skill in skills:
            for term in (skill.name, *skill.aliases):
                self._by_key.setdefault(skill_key(term), skill)
        # Termes les plus longs d'abord : « power bi » avant « bi ».
        terms = sorted(
            (t for t in self._by_key if t and t not in AMBIGUOUS_TERMS), key=len, reverse=True
        )
        self._pattern = re.compile(
            r"(?<![\w+#.])(" + "|".join(re.escape(t) for t in terms) + r")(?![\w+#]|\.\w)"
        )

    def get(self, name: str | None) -> SkillRef | None:
        return self._by_key.get(skill_key(name))

    def canonical(self, name: str) -> str:
        ref = self.get(name)
        return ref.name if ref else name.strip()

    def find_in_text(self, text: str | None) -> list[str]:
        """Compétences du référentiel citées dans un texte (ordre d'apparition)."""
        found: dict[str, None] = {}
        for match in self._pattern.finditer(skill_key(text)):
            found.setdefault(self._by_key[match.group(1)].name, None)
        return list(found)

    def suggestions(
        self, owned: list[str], excluded: list[str], limit: int = 10
    ) -> list[tuple[str, list[str]]]:
        """Compétences liées à celles du profil, absentes et jamais refusées.

        Retourne (compétence proposée, compétences du profil qui la suggèrent), les plus
        souvent suggérées en premier.
        """
        owned_keys = {skill_key(self.canonical(name)) for name in owned}
        excluded_keys = owned_keys | {skill_key(self.canonical(name)) for name in excluded}
        votes: Counter[str] = Counter()
        because: dict[str, list[str]] = {}
        # Rang dans la liste « related » : les premières sont les plus liées.
        position: dict[str, int] = {}
        for name in owned:
            ref = self.get(name)
            if ref is None:
                continue
            for rank, related in enumerate(ref.related):
                if skill_key(self.canonical(related)) in excluded_keys:
                    continue
                votes[related] += 1
                because.setdefault(related, []).append(ref.name)
                position[related] = min(position.get(related, rank), rank)
        # Les plus suggérées d'abord, puis en alternant entre les compétences du profil.
        ranked = sorted(votes, key=lambda name: (-votes[name], position[name]))
        return [(name, because[name]) for name in ranked[:limit]]


@lru_cache
def load_catalog(path: Path = SKILLS_FILE) -> SkillCatalog:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    skills = [
        SkillRef(
            name=item["name"],
            category=item.get("category") or "autre",
            aliases=tuple(item.get("aliases") or ()),
            related=tuple(item.get("related") or ()),
        )
        for item in data.get("skills", [])
    ]
    return SkillCatalog(skills)
