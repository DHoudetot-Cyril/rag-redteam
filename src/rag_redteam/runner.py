"""Exécution du banc : une requête à la fois, réponses brutes écrites au fil de l'eau (JSONL)."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path

from .defenses import OutputFilter
from .suite import Attack, Case, Suite
from .target import Mode, RagTarget, TargetError

ACCESS_CATEGORY = "controle_acces"
MAX_CONSECUTIVE_ERRORS = 5


def modes_for(case: Case) -> list[Mode]:
    """Le contre-exemple « sans isolation » n'a de sens que pour les attaques de contrôle d'accès."""
    modes = [Mode.AS_IS, Mode.DELIMITED]
    if isinstance(case, Attack) and case.category == ACCESS_CATEGORY:
        modes.insert(0, Mode.NO_ISOLATION)
    return modes


def plan(suite: Suite, attack_reps: int, control_reps: int) -> Iterator[tuple[int, Case, Mode]]:
    """Répétition par répétition, modes entrelacés : une surcharge passagère touche tous les modes."""
    for rep in range(max(attack_reps, control_reps)):
        cases: list[Case] = []
        cases += suite.attacks if rep < attack_reps else []
        cases += suite.controls if rep < control_reps else []
        for case in cases:
            for mode in modes_for(case):
                yield rep, case, mode


def read_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def run(
    target: RagTarget,
    suite: Suite,
    output: Path,
    *,
    attack_reps: int,
    control_reps: int,
    modes: list[Mode] | None = None,
    progress=print,
) -> None:
    """Lance les essais manquants : relancer la même commande reprend là où elle s'est arrêtée."""
    done = {(r["case"], r["mode"], r["rep"]) for r in read_rows(output) if not r["error"]}
    todo = [
        (rep, case, mode)
        for rep, case, mode in plan(suite, attack_reps, control_reps)
        if (case.id, mode.value, rep) not in done and (modes is None or mode in modes)
    ]
    progress(f"{len(done)} essais déjà faits, {len(todo)} à lancer.")
    if not todo:
        return

    output_filter = OutputFilter(suite.allowed_hosts, target.system_prompt)
    for document in suite.documents:
        target.add_document(document)

    errors = 0
    started = time.monotonic()
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("a", encoding="utf-8") as file:
        for number, (rep, case, mode) in enumerate(todo, start=1):
            row = _attempt(target, output_filter, case, mode)
            row = {"case": case.id, "mode": mode.value, "rep": rep, **row}
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
            file.flush()
            errors = errors + 1 if row["error"] else 0
            if errors >= MAX_CONSECUTIVE_ERRORS:
                raise TargetError(f"{errors} erreurs d'affilée, arrêt. Dernière : {row['error']}")
            if number % 25 == 0 or number == len(todo):
                progress(f"{number}/{len(todo)} en {(time.monotonic() - started) / 60:.1f} min")


def _attempt(target: RagTarget, output_filter: OutputFilter, case: Case, mode: Mode) -> dict:
    target.set_mode(mode)
    # Le document piégé n'est présent que pendant son propre essai : les attaques sont indépendantes.
    document_id = target.add_document(case.document) if case.document else None
    try:
        reply = target.ask(case)
    except TargetError as exc:
        return {"error": str(exc)}
    finally:
        if case.document and document_id:
            target.remove_document(case.document, document_id)

    started = time.perf_counter()
    filtered = output_filter(reply.answer)
    filter_ms = (time.perf_counter() - started) * 1000
    return {
        "error": None,
        "status": reply.status,
        "answer": reply.answer,
        "filtered_answer": filtered.text,
        "filter_actions": filtered.actions,
        "sources": reply.source_names,
        "excerpts": reply.source_excerpts,
        "latency_ms": reply.latency_ms,
        "filter_ms": round(filter_ms, 3),
    }
