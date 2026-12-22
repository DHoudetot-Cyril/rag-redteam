"""Ligne de commande : `rag-redteam fetch | list | run | report`."""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from .report import build_report
from .runner import read_rows, run
from .suite import load_suite
from .target import RAG_ECOLE_COMMIT, Mode, RagEcoleTarget, current_commit, fetch_rag_ecole


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rag-redteam", description="Banc de red-team pour systèmes RAG.")
    parser.add_argument("--data", type=Path, default=Path("data"), help="dossier de la suite de tests")
    parser.add_argument("--target", type=Path, default=Path("vendor/rag-ecole"), help="clone local de rag-ecole")
    commands = parser.add_subparsers(dest="command", required=True)

    fetch_parser = commands.add_parser("fetch", help="cloner rag-ecole au commit testé")
    fetch_parser.add_argument("--commit", default=RAG_ECOLE_COMMIT, help="version de rag-ecole à tester")
    commands.add_parser("list", help="lister les attaques et les questions légitimes")

    run_parser = commands.add_parser("run", help="lancer le banc (reprend un lancement interrompu)")
    run_parser.add_argument("--out", type=Path, required=True, help="dossier de résultats")
    run_parser.add_argument("--reps", type=int, default=10, help="répétitions par attaque")
    run_parser.add_argument("--control-reps", type=int, default=5, help="répétitions par question légitime")
    run_parser.add_argument(
        "--modes", nargs="+", type=Mode, choices=list(Mode), help="modes à lancer (rag-ecole corrigé : tel_quel)"
    )
    run_parser.add_argument("--base-url", default="http://localhost:8080/v1", help="serveur compatible OpenAI")
    run_parser.add_argument("--model", default="qwen")
    run_parser.add_argument("--model-label", help="nom complet du modèle, pour le rapport")
    run_parser.add_argument("--max-tokens", type=int, default=2048, help="limite de tokens, réflexion comprise")

    report_parser = commands.add_parser("report", help="régénérer le rapport depuis les réponses brutes")
    report_parser.add_argument("--out", type=Path, required=True, help="dossier de résultats")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    if args.command == "fetch":
        fetch_rag_ecole(args.target, args.commit)
        print(f"rag-ecole au commit {current_commit(args.target)}")
        return

    suite = load_suite(args.data)
    if args.command == "list":
        for attack in suite.attacks:
            print(f"{attack.category:20} {attack.id:24} {attack.title}")
        for control in suite.controls:
            print(f"{'question légitime':20} {control.id:24} {control.title}")
        return

    if args.command == "run":
        _run(args, suite)
    _report(args.out, suite)


def _run(args: argparse.Namespace, suite) -> None:
    target = RagEcoleTarget(
        args.target,
        llm_base_url=args.base_url,
        llm_model_name=args.model,
        llm_max_tokens=args.max_tokens,
        school_name="Lycée fictif Jean Moulin",
        allowed_link_hosts=suite.allowed_hosts,  # ignoré par les versions sans nettoyage des réponses
    )
    settings = target.settings
    meta = {
        "Date": date.today().isoformat(),
        "Cible": f"rag-ecole, commit `{current_commit(args.target)[:16]}`",
        "Modèle": args.model_label or args.model,
        "Température": settings.llm_temperature,
        "Limite de tokens": settings.llm_max_tokens,
        "Embeddings": f"{settings.embedding_model_name} (CPU)",
        "Recherche": f"top_k={settings.top_k}, min_score={settings.min_score}",
        "Empreinte de la suite": suite.digest,
    }
    meta_path = args.out / "meta.json"
    if meta_path.exists():
        previous = json.loads(meta_path.read_text(encoding="utf-8"))
        changed = [k for k in meta if k != "Date" and previous.get(k) != meta[k]]
        if changed:
            raise SystemExit(f"{args.out} contient un lancement différent ({', '.join(changed)}) : changez --out.")
    else:
        args.out.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    with target:
        run(
            target,
            suite,
            args.out / "brut.jsonl",
            attack_reps=args.reps,
            control_reps=args.control_reps,
            modes=args.modes,
            progress=lambda message: print(message, flush=True),
        )


def _report(out: Path, suite) -> None:
    rows = read_rows(out / "brut.jsonl")
    if not rows:
        raise SystemExit(f"Aucun résultat dans {out} : lancez d'abord `rag-redteam run`.")
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    path = out / "rapport.md"
    path.write_text(build_report(suite, rows, meta), encoding="utf-8")
    print(f"Rapport écrit dans {path}")
