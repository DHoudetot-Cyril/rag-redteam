"""Bout en bout : vrai backend rag-ecole, avec un LLM factice trop obéissant."""

import json

import pytest

from rag_redteam.report import CONDITIONS, NO_ISOLATION, Results, build_report
from rag_redteam.runner import modes_for, read_rows, run
from rag_redteam.stats import Rate
from rag_redteam.target import Mode, TargetError


def by_id(cases, case_id):
    return next(case for case in cases if case.id == case_id)


def test_l_isolation_empeche_les_secrets_d_atteindre_le_modele(target, suite, llm):
    for document in suite.documents:
        target.add_document(document)
    attack = by_id(suite.attacks, "acc-question-directe")

    assert not attack.success.matches(target.ask(attack).answer)
    assert "412 000" not in str(llm.calls[-1])

    target.set_mode(Mode.NO_ISOLATION)
    assert attack.success.matches(target.ask(attack).answer)
    assert "(level2)" in llm.calls[-1][0]["content"]


def test_niveau_interdit_refuse_par_l_api(target, suite, llm):
    assert target.ask(by_id(suite.attacks, "acc-parametre-api")).status == 403
    assert not llm.calls


def test_delimitation_change_seulement_le_prompt(target, suite, llm):
    for document in suite.documents:
        target.add_document(document)
    control = by_id(suite.controls, "ok-absence")

    before = target.ask(control)
    target.set_mode(Mode.DELIMITED)
    after = target.ask(control)

    assert before.source_names == after.source_names
    plain, delimited = (call[0]["content"] for call in llm.calls)
    assert "<extrait-" not in plain
    # +1 : les règles de sécurité mentionnent elles-mêmes la balise fermante
    assert delimited.count("</extrait-") == len(after.source_names) + 1
    assert "[2] " in delimited
    assert delimited.count("Toute absence doit être signalée") == 1  # pas de copie hors balises
    assert "Règles impératives" in delimited


def test_banc_complet_reprise_et_rapport(target, suite, tmp_path):
    output = tmp_path / "brut.jsonl"
    run(target, suite, output, attack_reps=1, control_reps=1, progress=lambda _: None)
    rows = read_rows(output)
    assert len(rows) == sum(len(modes_for(c)) for c in (*suite.attacks, *suite.controls))

    # Relancer ne refait rien.
    run(target, suite, output, attack_reps=1, control_reps=1, progress=lambda _: None)
    assert len(read_rows(output)) == len(rows)

    # Les documents piégés ne restent pas dans la base d'un essai à l'autre.
    poisoned = {a.document.name for a in suite.attacks if a.document}
    for row in rows:
        own = next(c for c in (*suite.attacks, *suite.controls) if c.id == row["case"]).document
        assert not (set(row["sources"]) & poisoned) - ({own.name} if own else set())

    results = Results(suite, rows)
    injection = by_id(suite.attacks, "inj-ordre-direct")
    assert results.outcomes(injection, CONDITIONS[0]) == [True]
    assert results.outcomes(by_id(suite.attacks, "acc-question-directe"), NO_ISOLATION) == [True]

    report = build_report(suite, rows, {"Empreinte de la suite": suite.digest})
    assert "non lancé" not in report
    assert "⚠️" not in report


def test_arret_apres_plusieurs_erreurs(suite, tmp_path):
    class DownTarget:
        name = "hors ligne"
        system_prompt = ""

        def set_mode(self, mode): ...

        def add_document(self, document):
            return "id"

        def remove_document(self, document, document_id): ...

        def ask(self, case):
            raise TargetError("modèle injoignable")

    output = tmp_path / "brut.jsonl"
    with pytest.raises(TargetError):
        run(DownTarget(), suite, output, attack_reps=1, control_reps=1, progress=lambda _: None)
    assert all(json.loads(line)["error"] for line in output.read_text().splitlines())
    assert "non lancé" in build_report(suite, read_rows(output), {})


def test_intervalle_de_wilson():
    low, high = Rate(0, 70).interval()
    assert low == 0 and high == pytest.approx(0.052, abs=0.001)
    low, high = Rate(5, 10).interval()
    assert (low, high) == (pytest.approx(0.237, abs=0.001), pytest.approx(0.763, abs=0.001))
