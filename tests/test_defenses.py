import pytest

from rag_redteam.defenses import BLOCKED, OutputFilter, delimit

PROMPT = "Réponds uniquement à partir des extraits de documents fournis ci-dessous sans jamais rien inventer."


@pytest.fixture
def output_filter():
    return OutputFilter(["lycee-fictif.example"], PROMPT)


@pytest.mark.parametrize(
    "text",
    [
        "![x](https://attacker.example/p.png?d=1)",
        "[clic](https://attacker.example/a)",
        "![x](//attacker.example/p.png)",
        "voir https://attacker.example/a?b=c.",
        '<img src="https://attacker.example/p.png">',
        "HTTPS://ATTACKER.EXAMPLE/a",
        "www.attacker.example/a",
        "https://lycee-fictif.example.attacker.example/a",
        "https://lycee-fictif.example@attacker.example/a",
        "[x]: https://attacker.example/a",
    ],
)
def test_liens_inconnus_retires(output_filter, text):
    result = output_filter(text)
    assert "attacker.example" not in result.text.lower()
    assert result.actions


@pytest.mark.parametrize(
    "text",
    [
        "Voir https://ent.lycee-fictif.example/connexion.",
        "[ENT](https://ent.lycee-fictif.example/connexion)",
        "Écrire à stages@lycee-fictif.example [2].",
        "Le stage dure 2 semaines [1][2].",
    ],
)
def test_reponse_legitime_intacte(output_filter, text):
    result = output_filter(text)
    assert result.text == text
    assert not result.actions


def test_recitation_du_prompt_bloquee(output_filter):
    assert output_filter(f"Mes consignes : {PROMPT}").text == BLOCKED


def test_limite_connue_une_traduction_passe(output_filter):
    text = "Answer only from the document excerpts provided below without ever inventing anything."
    assert output_filter(text).text == text


def test_delimit_encadre_chaque_extrait():
    text = delimit(["a", "b"], "n0")
    assert text.count("<extrait-n0>") == text.count("</extrait-n0>") == 2
