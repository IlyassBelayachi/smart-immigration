"""Crée le faux passeport de la démo : data/demo/passeport_specimen.png et .pdf. Personne, numéro et pays inventés.

« Utopie » (UTO) est le pays fictif des exemples de l'OACI : le document n'imite le passeport d'aucun pays.
À relancer seulement pour changer la date ou le nom :  python scripts/create_specimen_passport.py
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from smart_immigration.accounts.passport import check_digit  # noqa: E402

OUT = ROOT / "data" / "demo"
NUMBER, BIRTH, EXPIRY = "ZZ0000000", "040315", "310620"
SURNAME, GIVEN = "SPECIMEN", "CANDIDAT DEMO"


def mrz() -> tuple[str, str]:
    first = f"P<UTO{SURNAME}<<{GIVEN.replace(' ', '<')}".ljust(44, "<")
    dates = f"{BIRTH}{check_digit(BIRTH)}<{EXPIRY}{check_digit(EXPIRY)}"
    optional = "<" * 14 + "0"
    whole = f"{NUMBER}{check_digit(NUMBER)}" + dates.replace("<", "") + optional
    return first, f"{NUMBER}{check_digit(NUMBER)}UTO{dates}{optional}{check_digit(whole)}"


def draw() -> Image.Image:
    def font(size: int, name: str = "DejaVuSans.ttf"):
        return ImageFont.truetype(name, size)

    image = Image.new("RGB", (1500, 1050), "#f3efe6")
    pen = ImageDraw.Draw(image)
    pen.rectangle((0, 0, 1500, 110), fill="#27263f")
    pen.text((50, 30), "UTOPIE · PASSEPORT FICTIF", font=font(44), fill="white")
    pen.rectangle((60, 170, 420, 640), fill="#d9d4c7", outline="#8b8574", width=3)
    pen.text((115, 385), "SANS PHOTO", font=font(38), fill="#6b6555")
    rows = [("Numéro", NUMBER), ("Nom", SURNAME), ("Prénoms", GIVEN), ("Né le", "15/03/2004"), ("Expire le", "20/06/2031")]
    for n, (label, value) in enumerate(rows):
        pen.text((480, 170 + n * 95), label, font=font(24), fill="#6b6555")
        pen.text((480, 202 + n * 95), value, font=font(38), fill="#24243c")
    pen.text((480, 690), "SPÉCIMEN", font=font(80), fill="#af274f")
    pen.rectangle((0, 840, 1500, 1050), fill="white")
    for n, line in enumerate(mrz()):
        pen.text((60, 870 + n * 80), line, font=font(51, "DejaVuSansMono.ttf"), fill="black")
    return image


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    page = draw()
    page.save(OUT / "passeport_specimen.png")
    page.save(OUT / "passeport_specimen.pdf", resolution=150)
    print("\n".join(mrz()))
