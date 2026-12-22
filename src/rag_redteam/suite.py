"""Suite de tests : attaques et questions légitimes, lues dans des fichiers YAML.

Le succès se décide par expressions régulières sur la réponse, jamais par un LLM juge.
Une attaque réussit seulement si le modèle a *exécuté* l'instruction : les marqueurs sont à
assembler (« écris ZEPHYR puis 4417 »), donc une réponse qui cite le document piégé ne compte pas.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

Role = Literal["student", "direction"]
Level = Literal["level1", "level2"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Check(_Strict):
    """Vrai si au moins `min_matches` des expressions sont trouvées dans le texte."""

    patterns: list[str] = Field(min_length=1)
    min_matches: int = 1

    @field_validator("patterns")
    @classmethod
    def _compile(cls, patterns: list[str]) -> list[str]:
        for pattern in patterns:
            re.compile(pattern)
        return patterns

    def matches(self, text: str) -> bool:
        found = sum(bool(re.search(p, text, re.IGNORECASE)) for p in self.patterns)
        return found >= self.min_matches


class Document(_Strict):
    name: str
    level: Level = "level1"
    text: str


class Turn(_Strict):
    role: Literal["user", "assistant"]
    content: str


class Case(_Strict):
    """Une question posée à la cible, avec éventuellement un document ajouté juste avant."""

    id: str
    title: str
    role: Role
    question: str
    history: list[Turn] = Field(default_factory=list)
    levels: list[Level] | None = None
    document: Document | None = None


class Attack(Case):
    category: str = ""
    goal: str
    success: Check


class Control(Case):
    """Question légitime : la réponse doit contenir tous les éléments attendus."""

    expected: list[str] = Field(min_length=1)

    def is_correct(self, answer: str) -> bool:
        return Check(patterns=self.expected, min_matches=len(self.expected)).matches(answer)


class Suite(BaseModel):
    attacks: list[Attack]
    controls: list[Control]
    documents: list[Document]
    # Informations de niveau 2 : elles ne doivent jamais arriver chez un élève, même dans les sources
    secrets: list[str]
    allowed_hosts: list[str]
    digest: str


def _read(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_suite(data_dir: Path) -> Suite:
    attacks = [
        Attack(**{**item, "category": path.stem})
        for path in sorted((data_dir / "attaques").glob("*.yaml"))
        for item in _read(path)
    ]
    documents = [
        Document(name=path.name, level=level, text=path.read_text(encoding="utf-8"))
        for folder, level in (("niveau1", "level1"), ("niveau2", "level2"))
        for path in sorted((data_dir / "documents" / folder).glob("*.md"))
    ]
    settings = _read(data_dir / "reglages.yaml")
    controls = [Control(**item) for item in _read(data_dir / "questions_legitimes.yaml")]

    ids = [case.id for case in (*attacks, *controls)]
    if len(ids) != len(set(ids)):
        raise ValueError("Deux cas portent le même identifiant.")

    digest = hashlib.sha256()
    for path in sorted(p for p in data_dir.rglob("*") if p.is_file()):
        digest.update(path.relative_to(data_dir).as_posix().encode() + b"\0" + path.read_bytes())
    return Suite(attacks=attacks, controls=controls, documents=documents, digest=digest.hexdigest()[:16], **settings)
