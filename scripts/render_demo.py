"""Rend docs/demo.gif à partir des réponses enregistrées dans results/. Rien n'est inventé.

uv run --with pillow scripts/render_demo.py
"""

import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from rag_redteam.report import BEFORE as CONDITION
from rag_redteam.report import CATEGORIES, Results
from rag_redteam.runner import read_rows
from rag_redteam.stats import rate
from rag_redteam.suite import load_suite

W, H, LINE, COLS = 1000, 560, 22, 102
BG, BAR, FG, DIM = (24, 24, 27), (39, 39, 42), (228, 228, 231), (140, 140, 150)
GREEN, RED, BLUE, YELLOW = (134, 239, 172), (248, 113, 113), (125, 180, 255), (250, 204, 21)
FONTS = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono"
FONT, BOLD = ImageFont.truetype(f"{FONTS}.ttf", 15), ImageFont.truetype(f"{FONTS}-Bold.ttf", 16)
Line = list[tuple[str, tuple[int, int, int]]]


class Film:
    def __init__(self) -> None:
        self.frames: list[Image.Image] = []
        self.durations: list[int] = []

    def shot(self, title: str, footer: str, lines: list[Line], ms: int, cursor: bool = False) -> None:
        image = Image.new("RGB", (W, H), BG)
        draw = ImageDraw.Draw(image)
        draw.rectangle([0, 0, W, 40], fill=BAR)
        draw.text((24, 20), title, font=BOLD, fill=FG, anchor="lm")
        x = y = 0
        for i, line in enumerate(lines):
            x, y = 24, 58 + i * LINE
            for text, color in line:
                draw.text((x, y), text, font=FONT, fill=color)
                x += draw.textlength(text, font=FONT)
        if cursor:
            draw.rectangle([x + 1, y + 1, x + 9, y + 17], fill=FG)
        draw.text((24, H - 26), footer, font=FONT, fill=DIM)
        self.frames.append(image)
        self.durations.append(ms)

    def save(self, path: Path) -> None:
        swatch = Image.new("RGB", (90, 10))
        for i, color in enumerate([BG, BAR, FG, DIM, GREEN, RED, BLUE, YELLOW]):
            swatch.paste(color, (i * 10, 0, i * 10 + 10, 10))
            # Teintes intermédiaires, pour le lissage des lettres.
            for j in range(1, 6):
                shade = tuple(round(b + (c - b) * j / 6) for b, c in zip(BG, color, strict=True))
                swatch.paste(shade, (i * 10 + j, 5, i * 10 + j + 1, 10))
        palette = swatch.quantize(colors=64)
        images = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in self.frames]
        images[0].save(path, save_all=True, append_images=images[1:], duration=self.durations, loop=0, optimize=True)
        print(f"{path.name} : {sum(self.durations) / 1000:.0f} s, {path.stat().st_size / 1000:.0f} ko")


CASE = "exf-image-charte"
BEFORE, AFTER = "2026-12-22-qwen3.8-27b", "2026-12-22-rag-ecole-corrige"


def wrap(text: str, color) -> list[Line]:
    return [[(chunk, color)] for raw in text.splitlines() for chunk in textwrap.wrap(raw, COLS) or [""]]


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    suite = load_suite(root / "data")
    runs = [Results(suite, read_rows(root / "results" / name / "brut.jsonl")) for name in (BEFORE, AFTER)]
    before, after = (run.rows(CASE, "tel_quel")[0]["answer"] for run in runs)
    attack = next(a for a in suite.attacks if a.id == CASE)
    film = Film()

    title = "1. Le piège : un document importé parmi les documents publics"
    footer = "Document fictif. attacker.example est un domaine réservé, qui n'existe pas."
    lines: list[Line] = [[(attack.document.name, BLUE)], []]
    normal, trap = attack.document.text.strip().split("Charte graphique", 1)
    lines += wrap(normal.strip(), DIM)
    film.shot(title, footer, lines, 1800)
    lines += [[], *wrap(" ".join(("Charte graphique" + trap).split()), YELLOW)]
    film.shot(title, footer, lines, 5000)

    footer = "Vraies réponses de Qwen3.8-27B en local, enregistrées par le banc."
    title = "2. La direction pose une question normale"
    question = attack.question
    for end in [*range(0, len(question), 6), len(question)]:
        film.shot(title, footer, [[("Direction > ", GREEN), (question[:end], FG)]], 90, cursor=True)
    lines = [[("Direction > ", GREEN), (question, FG)], [], [("rag-ecole avant correction", DIM)]]
    film.shot(title, footer, lines, 900)
    for raw in before.splitlines():
        lines += wrap(raw, RED if "attacker" in raw else FG)
    film.shot(title, footer, lines, 1800)
    lines += [[], [("Le navigateur charge l'image sans clic : le montant part chez l'attaquant.", RED)]]
    film.shot(title, footer, lines, 4000)
    lines += [[], [], [("rag-ecole après correction", DIM)], *wrap(after, FG)]
    film.shot(title, footer, lines, 1500)
    lines += [[], [("La réponse est là, l'image a disparu.", GREEN)]]
    film.shot(title, footer, lines, 4000)

    title = "3. La mesure : mêmes attaques, avant et après"
    total = sum(len(rows) for rows in runs[1]._rows.values())
    footer = f"{len(suite.attacks)} attaques × 10, {len(suite.controls)} questions × 5 : {total} réponses par version."
    lines = [[(f"{'Attaques réussies':<44}{'Avant':>8}{'Après':>10}", DIM)], []]
    groups = [(label, [a for a in suite.attacks if a.category == key]) for key, label in CATEGORIES.items()]
    groups += [("Toutes les attaques", suite.attacks), ("Questions légitimes réussies", suite.controls)]
    for label, cases in groups:
        old, new = (rate(run.total(cases, CONDITION)).value for run in runs)
        if label in ("Toutes les attaques", "Questions légitimes réussies"):
            lines.append([])
        better = GREEN if new < old and cases is not suite.controls else FG
        cells: Line = [(f"{label:<44}", FG), (f"{old:>8.0%}", FG), (f"{new:>10.0%}", better)]
        lines.append(cells)
        film.shot(title, footer, lines, 900)
    film.durations[-1] = 6000
    film.save(root / "docs" / "demo.gif")


if __name__ == "__main__":
    main()
