"""Profil réutilisable du candidat : informations et documents donnés une seule fois, repris dans chaque demande."""
from __future__ import annotations

from io import BytesIO
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .common import audit, require
from .db import get_session
from .models import CandidateProfile, ProfileDocument, RequestDocument, User
from .passport import PassportReading, passport_summary, reading_or_422, router as passport_router
from .recommend import BY_MOTIVE, COMMON

router = APIRouter(tags=["profil"])
router.include_router(passport_router)

# Seulement les champs qui restent vrais d'une demande à l'autre (pas la date de départ, la durée, le projet...).
# Les libellés viennent du formulaire de demande : un même champ porte le même nom aux deux endroits.
_LABELS = COMMON | BY_MOTIVE["work"] | BY_MOTIVE["skilled_work"]
REUSABLE_FIELDS = {key: _LABELS[key] for key in (
    "nationality", "residence", "situation", "previous_applications",
    "education", "qualification", "languages", "certifications",
    "occupation", "experience", "career",
    "funding", "budget", "accompanying",
)}
# Catégories de rangement, pas une liste officielle de pièces exigées.
DOCUMENT_KINDS = {
    "acceptance": "Lettre d’acceptation",
    "passport": "Passeport", "photo": "Photo d’identité", "civil_status": "État civil", "cv": "CV",
    "diploma": "Diplôme", "transcript": "Relevé de notes", "language_test": "Test de langue",
    "work_certificate": "Attestation de travail", "financial": "Justificatif financier", "other": "Autre document",
}
DocumentKind = Literal["acceptance", "passport", "photo", "civil_status", "cv", "diploma", "transcript", "language_test",
                       "work_certificate", "financial", "other"]
MAX_VALUE = 1200
MAX_DOCUMENTS = 15
MAX_DOCUMENT_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 40_000_000


def clean_values(values: dict) -> dict[str, str]:
    """Garde les réponses réutilisables non vides. Une information absente reste absente (jamais devinée)."""
    cleaned = {key: value.strip() for key, value in values.items()
               if key in REUSABLE_FIELDS and isinstance(value, str) and value.strip()}
    if any(len(value) > MAX_VALUE for value in cleaned.values()):
        raise ValueError(f"Une réponse du profil doit faire au maximum {MAX_VALUE} caractères.")
    return cleaned


def merge_into_profile(db: Session, user: User, values: dict[str, str]) -> None:
    """Complète le profil avec les réponses d'une demande, sans effacer le reste."""
    saved = db.get(CandidateProfile, user.id)
    db.merge(CandidateProfile(user_id=user.id, values={**(saved.values if saved else {}), **values}))
    audit(db, user.id, "reusable_profile_saved")


def detect_media_type(content: bytes) -> str:
    """Le type vient du contenu du fichier, jamais du nom ou du type annoncé par le navigateur."""
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    try:
        with Image.open(BytesIO(content), formats=("JPEG", "PNG")) as image:
            if image.width * image.height > MAX_PIXELS:
                raise ValueError("Image trop grande.")
            image.verify()
            return f"image/{image.format.lower()}"
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError) as error:
        raise ValueError("Formats acceptés : PDF, JPG ou PNG.") from error


def clean_filename(name: str | None) -> str:
    name = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    return "".join(char for char in name if char.isprintable()).strip()[-255:] or "document"


def file_response(filename: str, media_type: str, content: bytes) -> Response:
    return Response(content, media_type=media_type, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


def serialize_document(document: ProfileDocument | RequestDocument) -> dict:
    return {"id": document.id, "kind": document.kind, "label": DOCUMENT_KINDS.get(document.kind, document.kind),
            "filename": document.filename, "media_type": document.media_type}


def owned_document(db: Session, user: User, document_id: int) -> ProfileDocument:
    document = db.get(ProfileDocument, document_id)
    if document is None or document.user_id != user.id:
        raise HTTPException(404, "Document introuvable dans votre profil.")
    return document


def copy_documents(db: Session, user: User, document_ids: list[int]) -> list[RequestDocument]:
    """Copie figée : changer le profil plus tard ne modifie pas une demande déjà envoyée."""
    documents = [owned_document(db, user, document_id) for document_id in dict.fromkeys(document_ids)]
    return [RequestDocument(kind=d.kind, filename=d.filename, media_type=d.media_type, content=d.content)
            for d in documents]


# ---------- Routes (le candidat ne voit et ne modifie que son propre profil) ----------
@router.get("/profile")
def get_profile(user: User = Depends(require("candidate")), db: Session = Depends(get_session)):
    saved = db.get(CandidateProfile, user.id)
    documents = db.scalars(select(ProfileDocument).where(ProfileDocument.user_id == user.id).order_by(ProfileDocument.id))
    return {"fields": REUSABLE_FIELDS, "values": saved.values if saved else {},
            "passport": passport_summary(db, user), "document_kinds": DOCUMENT_KINDS, "documents": [serialize_document(d) for d in documents]}


class ReusableProfileBody(BaseModel):
    values: dict[str, str]

    @field_validator("values")
    @classmethod
    def check_values(cls, values):
        if not values.keys() <= REUSABLE_FIELDS.keys():
            raise ValueError("Champ de profil inconnu.")
        return clean_values(values)


@router.put("/profile")
def save_profile(body: ReusableProfileBody, user: User = Depends(require("candidate")), db: Session = Depends(get_session)):
    db.merge(CandidateProfile(user_id=user.id, values=body.values))
    audit(db, user.id, "reusable_profile_saved")
    return {"values": body.values}


@router.post("/profile/documents", status_code=201)
def add_document(kind: DocumentKind = Form(), file: UploadFile = File(), user: User = Depends(require("candidate")),
                 db: Session = Depends(get_session)):
    count = db.scalar(select(func.count()).select_from(ProfileDocument).where(ProfileDocument.user_id == user.id))
    if count >= MAX_DOCUMENTS:
        raise HTTPException(409, f"Votre profil contient déjà {MAX_DOCUMENTS} documents. Supprimez-en un d’abord.")
    content = file.file.read(MAX_DOCUMENT_BYTES + 1)
    if len(content) > MAX_DOCUMENT_BYTES:
        raise HTTPException(413, "Fichier trop gros (5 Mo maximum).")
    try:
        media_type = detect_media_type(content)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    document = ProfileDocument(user_id=user.id, kind=kind, filename=clean_filename(file.filename),
                               media_type=media_type, content=content)
    db.add(document)
    db.flush()
    audit(db, user.id, "profile_document_added", f"{document.id}:{kind}")
    return serialize_document(document)


@router.get("/profile/documents/{document_id}")
def download_document(document_id: int, user: User = Depends(require("candidate")), db: Session = Depends(get_session)):
    document = owned_document(db, user, document_id)
    return file_response(document.filename, document.media_type, document.content)


@router.post("/profile/documents/{document_id}/passport", response_model=PassportReading)
def read_document_as_passport(document_id: int, user: User = Depends(require("candidate")), db: Session = Depends(get_session)):
    """Propose le numéro et la date lus. N'enregistre rien : le candidat confirme avec PUT /profile/passport."""
    document = owned_document(db, user, document_id)
    if document.kind != "passport":
        raise HTTPException(422, "Ce document n'est pas rangé dans « Passeport ».")
    return reading_or_422(document.content, document.media_type, user.full_name)


@router.delete("/profile/documents/{document_id}", status_code=204)
def delete_document(document_id: int, user: User = Depends(require("candidate")), db: Session = Depends(get_session)):
    db.delete(owned_document(db, user, document_id))
    audit(db, user.id, "profile_document_deleted", str(document_id))
