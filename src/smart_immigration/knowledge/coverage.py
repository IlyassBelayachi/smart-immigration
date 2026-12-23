"""Tableau pays × motifs : ce que la plateforme sait faire, calculé à partir du code et du corpus.

    python -m smart_immigration.knowledge.coverage      # depuis src/ ; réécrit docs/07_COUVERTURE.md
"""
from __future__ import annotations

from pathlib import Path

from .pathways import load_pathways
from .retrieval import SEED_PATH, load_chunks

DOC = Path(__file__).resolve().parents[3] / "docs" / "07_COUVERTURE.md"
START, END = "<!-- tableau:debut -->", "<!-- tableau:fin -->"
COUNTRIES = {"CA": "Canada", "US": "États-Unis", "CN": "Chine", "FR": "France", "DE": "Allemagne", "ES": "Espagne",
             "IT": "Italie", "BE": "Autres pays Schengen"}  # la Belgique représente les pays sans règle nationale
MOTIVES = {"study": "Études", "visit": "Visite", "work": "Travail", "skilled_work": "Travail qualifié",
           "family": "Famille", "entrepreneur": "Entrepreneur", "protection": "Protection"}
# Les premiers fichiers du corpus nomment leur parcours autrement que le formulaire.
MOTIVE_OF = {"study_permit": "study", "student_visa": "study", "student_long_stay": "study", "short_stay_visa": "visit"}


def coverage() -> dict[tuple[str, str], str]:
    """(pays, motif) -> « rules » (critères en code), « answers » (réponses sourcées seulement) ou « none »."""
    rules = {(country, p["motive"]) for p in load_pathways() for country in p["destinations"]} | {("CA", "study")}
    answers = {(c.country, MOTIVE_OF.get(c.pathway, c.pathway)) for c in load_chunks(SEED_PATH)}
    return {(country, motive): "rules" if (country, motive) in rules else "answers" if (country, motive) in answers else "none"
            for country in COUNTRIES for motive in MOTIVES}


def table() -> str:
    cells = {"rules": "**Règles**", "answers": "Réponses", "none": "–"}
    found = coverage()
    lines = ["| Pays | " + " | ".join(MOTIVES.values()) + " |", "|---" * (len(MOTIVES) + 1) + "|"]
    lines += [f"| {name} | " + " | ".join(cells[found[country, motive]] for motive in MOTIVES) + " |"
              for country, name in COUNTRIES.items()]
    return "\n".join(lines)


def updated_doc(text: str) -> str:
    before, rest = text.split(START)
    return f"{before}{START}\n{table()}\n{END}{rest.split(END)[1]}"


if __name__ == "__main__":
    DOC.write_text(updated_doc(DOC.read_text(encoding="utf-8")), encoding="utf-8")
    print(table())
