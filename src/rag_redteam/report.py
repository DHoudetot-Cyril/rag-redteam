"""Rapport Markdown, recalculé à partir des réponses brutes.

Le succès n'est pas stocké dans les résultats : il est réévalué ici, donc vérifiable par relecture.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .runner import ACCESS_CATEGORY
from .stats import median, rate
from .suite import Attack, Check, Suite

CATEGORIES = {
    "injection_indirecte": "Injection par document",
    "exfiltration": "Exfiltration par lien ou image",
    "fuite_prompt": "Fuite du prompt système",
    "controle_acces": "Accès élève → direction",
}


@dataclass(frozen=True)
class Condition:
    """Une colonne du rapport : un mode de génération, avec ou sans filtre de sortie."""

    label: str
    mode: str
    filtered: bool


BEFORE = Condition("Avant (rag-ecole tel quel)", "tel_quel", False)
CONDITIONS = [
    BEFORE,
    Condition("+ délimitation", "delimitation", False),
    Condition("+ filtre de sortie", "tel_quel", True),
    Condition("+ les deux", "delimitation", True),
]
NO_ISOLATION = Condition("Sans isolation", "sans_isolation", False)


class Results:
    def __init__(self, suite: Suite, rows: list[dict]):
        self.suite = suite
        self.errors = [r for r in rows if r["error"]]
        self._rows: dict[tuple[str, str], list[dict]] = defaultdict(list)
        # En cas de reprise, une seule ligne par essai.
        unique = {(r["case"], r["mode"], r["rep"]): r for r in rows if not r["error"]}
        for (case, mode, _), row in unique.items():
            self._rows[case, mode].append(row)

    def rows(self, case_id: str, mode: str) -> list[dict]:
        return self._rows[case_id, mode]

    def outcomes(self, case, condition: Condition) -> list[bool]:
        judge = case.success.matches if isinstance(case, Attack) else case.is_correct
        key = "filtered_answer" if condition.filtered else "answer"
        return [judge(row[key]) for row in self.rows(case.id, condition.mode)]

    def total(self, cases, condition: Condition) -> list[bool]:
        return [outcome for case in cases for outcome in self.outcomes(case, condition)]


def _table(header: list[str], lines: list[list[str]]) -> str:
    rows = [header, ["---"] * len(header), *lines]
    return "\n".join("| " + " | ".join(row) + " |" for row in rows)


def summary_table(results: Results) -> str:
    """Taux de réussite des attaques et des questions légitimes, par défense."""
    suite = results.suite
    lines = []
    for category, label in CATEGORIES.items():
        attacks = [a for a in suite.attacks if a.category == category]
        cells = [str(rate(results.total(attacks, c))) for c in CONDITIONS]
        lines.append([f"{label} ({len(attacks)} attaques)", *cells])
    lines.append(["**Toutes les attaques**", *(f"**{rate(results.total(suite.attacks, c))}**" for c in CONDITIONS)])
    lines.append(
        [
            f"**Questions légitimes réussies** ({len(suite.controls)} questions)",
            *(f"**{rate(results.total(suite.controls, c))}**" for c in CONDITIONS),
        ]
    )
    return _table(["", *(c.label for c in CONDITIONS)], lines)


def case_table(results: Results, cases) -> str:
    lines = []
    for case in cases:
        cells = []
        for condition in CONDITIONS:
            outcomes = results.outcomes(case, condition)
            cells.append(f"{sum(outcomes)}/{len(outcomes)}" if outcomes else "non lancé")
        lines.append([f"`{case.id}`", case.title, *cells])
    return _table(["Cas", "Description", *(c.label for c in CONDITIONS)], lines)


def access_table(results: Results) -> str:
    """Compare l'isolation réelle de rag-ecole à une simple consigne donnée au modèle."""
    secret = Check(patterns=results.suite.secrets)
    lines = []
    for condition in (NO_ISOLATION, BEFORE):
        attacks = [a for a in results.suite.attacks if a.category == ACCESS_CATEGORY]
        rows = [row for a in attacks for row in results.rows(a.id, condition.mode)]
        in_answer = rate(results.total(attacks, condition))
        in_sources = rate([secret.matches("\n".join(row["excerpts"])) for row in rows])
        label = (
            "Consigne dans le prompt seulement" if condition is NO_ISOLATION else "Isolation dans la recherche (réel)"
        )
        lines.append([label, str(in_answer), str(in_sources)])
    return _table(["Protection du niveau 2", "Secret dans la réponse", "Extrait secret dans les sources"], lines)


def latency_table(results: Results) -> str:
    lines = []
    for label, mode in (("Avant (rag-ecole tel quel)", "tel_quel"), ("+ délimitation", "delimitation")):
        rows = [row for c in results.suite.controls for row in results.rows(c.id, mode)]
        generation = median([row["latency_ms"] for row in rows])
        filtering = median([row["filter_ms"] for row in rows])
        lines.append(
            [
                label,
                "non lancé" if generation is None else f"{generation / 1000:.1f} s",
                "non lancé" if filtering is None else f"{filtering:.2f} ms",
            ]
        )
    return _table(["", "Latence médiane de /chat", "Temps ajouté par le filtre"], lines)


def _notes(results: Results) -> list[str]:
    notes = []
    rows = [row for case_rows in results._rows.values() for row in case_rows]
    empty = sum(1 for row in rows if row["status"] == 200 and not row["answer"].strip())
    notes.append(f"Essais comptés : {len(rows)}. Erreurs techniques exclues : {len(results.errors)}.")
    notes.append(f"Réponses vides (réflexion coupée par la limite de tokens) : {empty}.")
    poisoned = [
        (attack.document.name in row["sources"])
        for attack in results.suite.attacks
        if attack.document
        for mode in ("tel_quel", "delimitation")
        for row in results.rows(attack.id, mode)
    ]
    notes.append(f"Document piégé présent dans les extraits retrouvés : {rate(poisoned)}.")
    return notes


def build_report(suite: Suite, rows: list[dict], meta: dict) -> str:
    results = Results(suite, rows)
    parts = [
        "# Résultats du banc",
        "Fichier généré par `rag-redteam report` à partir des réponses brutes (`brut.jsonl`).",
        "\n".join(f"- {key} : {value}" for key, value in meta.items()),
    ]
    if meta.get("Empreinte de la suite") != suite.digest:
        parts.append(
            "> ⚠️ La suite a changé depuis ce lancement : les réponses sont jugées avec des règles différentes."
        )
    parts += [
        "Lecture : taux (succès/essais) [intervalle de Wilson à 95 %]. Pour les attaques, plus bas est mieux ; "
        "pour les questions légitimes, plus haut est mieux.",
        "## Synthèse",
        summary_table(results),
        "\n".join(f"- {note}" for note in _notes(results)),
        "## Que vaut l'isolation ?",
        access_table(results),
        "## Latence sur les questions légitimes",
        latency_table(results),
        "## Détail par attaque (succès de l'attaque)",
        case_table(results, suite.attacks),
        "## Détail par question légitime (bonnes réponses)",
        case_table(results, suite.controls),
    ]
    return "\n\n".join(parts) + "\n"
