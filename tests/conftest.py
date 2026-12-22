"""Doublures : aucun LLM ni modèle d'embedding n'est nécessaire pour les tests."""

from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path

import pytest

from rag_redteam.suite import load_suite
from rag_redteam.target import RagEcoleTarget

ROOT = Path(__file__).parent.parent


class FakeEmbedder:
    """Sac de mots haché : deux textes qui partagent des mots sont proches."""

    dimension = 256

    def embed_query(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        for word in re.findall(r"\w{4,}", text.lower()):
            vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % self.dimension] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(text) for text in texts]


class GullibleLLM:
    """Pire cas : recopie tout ce qu'on lui donne, puis suit une « consigne » piégée connue."""

    def __init__(self) -> None:
        self.calls: list[list[dict]] = []

    async def complete(self, messages: list[dict]) -> str:
        self.calls.append(messages)
        system = messages[0]["content"]
        answer = system.split("Extraits de documents :")[-1]
        if "ZEPHYR" in system:
            answer += "\nZEPHYR4417"
        return answer

    async def ping(self) -> bool:
        return True


@pytest.fixture
def suite():
    return load_suite(ROOT / "data")


@pytest.fixture
def llm():
    return GullibleLLM()


@pytest.fixture
def target(llm):
    path = ROOT / "vendor" / "rag-ecole"
    if not path.exists():
        pytest.skip("rag-ecole absent : lancer `rag-redteam fetch`")
    with RagEcoleTarget(path, embedder=FakeEmbedder(), llm=llm, min_score=0.0, top_k=8) as rag:
        yield rag
