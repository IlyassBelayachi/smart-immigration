"""Lecture du passeport : numéro et date d'expiration, pris dans les deux lignes de code en bas de la page (MRZ).

- Ces lignes contiennent des chiffres de contrôle (norme OACI 9303). Un contrôle faux = pas de valeur, jamais une supposition.
- La lecture ne remplit rien toute seule : le candidat confirme, puis `save_passport` enregistre.
- Le document est une donnée non fiable : on n'en garde que ces deux champs, au format vérifié.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from . import security
from .cin_ocr import read_lines
from .common import audit, clean_passport, require
from .db import get_session
from .models import CandidatePassport, User

router = APIRouter(tags=["passeport"])
SPECIMEN_PATH = Path(__file__).resolve().parents[3] / "data" / "demo" / "passeport_specimen.pdf"
MAX_PAGES = 3
MAX_YEARS = 15  # au-delà, la date lue ou tapée est sûrement une erreur

# Confusions de l'OCR, corrigées seulement là où la norme impose un chiffre. Le chiffre de contrôle valide ensuite.
_DIGITS = str.maketrans("OQDILZSBG", "000112586")
_NUMERIC = "[0-9OQDILZSBG]"
# numéro (9) + contrôle, nationalité (3, ignorée : l'OCR y lit parfois « 0 » pour « O »), naissance (6) + contrôle, sexe, expiration (6) + contrôle
_LINE_2 = re.compile(rf"([A-Z0-9<]{{9}})({_NUMERIC})([A-Z0-9<]{{3}})({_NUMERIC}{{6}})({_NUMERIC})([MFX<])({_NUMERIC}{{6}})({_NUMERIC})")
_LINE_1 = re.compile(r"P[A-Z<][A-Z]{3}([A-Z]+(?:<[A-Z]+)*)<<([A-Z<]*)")


class PassportError(ValueError):
    """Lecture impossible ou douteuse : le candidat saisit lui-même."""


class PassportReading(BaseModel):
    number: str
    expiry: date
    expired: bool
    name_matches: bool | None = Field(description="Nom du passeport = nom du compte ; null si le nom n'a pas pu être lu")


def check_digit(value: str) -> int:
    """Chiffre de contrôle OACI 9303 : poids 7, 3, 1 ; A=10 ... Z=35 ; « < » = 0."""
    return sum((0 if c == "<" else int(c, 36)) * (7, 3, 1)[i % 3] for i, c in enumerate(value)) % 10


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.upper()) if not unicodedata.combining(c))


def _day(yymmdd: str) -> date:
    try:
        return date(2000 + int(yymmdd[:2]), int(yymmdd[2:4]), int(yymmdd[4:]))  # une expiration est toujours en 20xx
    except ValueError as error:
        raise PassportError("La date d'expiration lue n'existe pas.") from error


def parse(lines: list[str], full_name: str = "", today: date | None = None) -> PassportReading:
    """Lit la MRZ dans du texte déjà reconnu. Refuse au moindre chiffre de contrôle faux."""
    plain = [_plain(line) for line in lines]
    if not any("SPECIMEN" in re.sub(r"[^A-Z ]", "", line).split() for line in plain):
        raise PassportError("Pour la démonstration, le passeport doit porter la mention SPÉCIMEN.")
    codes = [re.sub(r"[^A-Z0-9<]", "", line.replace("«", "<<").replace("‹", "<")) for line in plain]
    found = {(number.rstrip("<"), expiry) for code in codes for number, expiry in _checked(code)}
    if len(found) != 1:
        raise PassportError("Les deux lignes de code en bas du passeport ne sont pas lisibles.")
    number, expiry_code = found.pop()
    try:
        number = clean_passport(number)
    except ValueError as error:
        raise PassportError(str(error)) from error
    expiry = _day(expiry_code)
    return PassportReading(number=number, expiry=expiry, expired=expiry < (today or date.today()),
                           name_matches=_same_name(codes, full_name))


def _checked(code: str):
    for start in range(len(code)):
        if not (m := _LINE_2.match(code, start)):
            continue
        number, number_check, _, birth, birth_check, _, expiry, expiry_check = m.groups()
        birth, expiry = birth.translate(_DIGITS), expiry.translate(_DIGITS)
        checks = (number_check + birth_check + expiry_check).translate(_DIGITS)
        if "".join(str(check_digit(part)) for part in (number, birth, expiry)) == checks:
            yield number, expiry


def _same_name(codes: list[str], full_name: str) -> bool | None:
    names = next((m.group(1) + "<" + m.group(2) for code in codes if (m := _LINE_1.search(code))), None)
    if not names or not full_name:
        return None
    read, account = set(names.split("<")) - {""}, set(re.findall(r"[A-Z]+", _plain(full_name)))
    # Tous les mots du compte doivent être sur le passeport, qui peut en porter davantage.
    return account <= read


def read_passport(content: bytes, media_type: str, full_name: str = "") -> PassportReading:
    if media_type != "application/pdf":
        lines = read_lines(content)
        if lines is None:
            raise PassportError("La lecture automatique n'est pas installée.")
        return parse(lines, full_name)
    from pypdfium2 import PdfDocument, PdfiumError

    from ..dossier.ocr import read_scanned_pages  # lecteur de Hicham, utilisé tel quel

    try:
        pdf = PdfDocument(content)
        try:
            pages = min(len(pdf), MAX_PAGES)
        finally:
            pdf.close()
        # On lit l'image de la page, comme une personne : le texte caché d'un PDF peut dire autre chose.
        recognized = read_scanned_pages(content, list(range(pages)))
    except (PdfiumError, ValueError) as error:
        raise PassportError("Impossible de lire ce PDF.") from error
    return parse([line for page in recognized.values() for line, _ in page], full_name)


# ---------- Routes (le candidat ne voit et ne modifie que son propre passeport) ----------
def passport_summary(db: Session, user: User) -> dict:
    saved = db.get(CandidatePassport, user.id)
    return {"expiry": saved.expiry.isoformat() if saved else None}


class PassportBody(BaseModel):
    number: str = Field(max_length=20)
    expiry: date

    @field_validator("number")
    @classmethod
    def check_number(cls, value):
        return clean_passport(value)

    @field_validator("expiry")
    @classmethod
    def check_expiry(cls, value):
        # Un passeport expiré est accepté : le critère du parcours le signalera.
        if abs(value - date.today()) > timedelta(days=366 * MAX_YEARS):
            raise ValueError("Vérifiez l'année d'expiration du passeport.")
        return value


@router.put("/profile/passport")
def save_passport(body: PassportBody, user: User = Depends(require("candidate")), db: Session = Depends(get_session)):
    user.passport_enc = security.encrypt(body.number)
    db.merge(CandidatePassport(user_id=user.id, expiry=body.expiry))
    db.flush()
    audit(db, user.id, "passport_confirmed")  # ni le numéro ni la date dans le journal
    return passport_summary(db, user)


@router.get("/profile/passport/specimen", include_in_schema=False)
def specimen() -> FileResponse:
    return FileResponse(SPECIMEN_PATH, media_type="application/pdf", filename="passeport_specimen.pdf")


def reading_or_422(content: bytes, media_type: str, full_name: str) -> PassportReading:
    try:
        return read_passport(content, media_type, full_name)
    except PassportError as error:
        raise HTTPException(422, f"{error} Saisissez le numéro et la date vous-même.") from error
