"""Routes : /auth (connexion, profil), /requests, /consultant. L'inscription candidat est dans signup.py."""
from __future__ import annotations

import hmac
import os
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..knowledge.pathways import form_pathways
from . import security
from .appointments import router as appointments_router
from .common import (DUMMY_HASH, audit, clean_cin, clean_passport, current_user, email_confirmation_required,  # noqa: F401
                     public, require, start_session)
from .db import get_session
from .models import Decision, ImmigrationRequest, OrchestrationTask, RequestDocument, RequestPdf, User
from .orientation import interview
from .profile import (MAX_DOCUMENTS, clean_filename, clean_values, copy_documents, file_response, merge_into_profile,
                      router as profile_router, serialize_document)
from .recommend import COMMON, BY_MOTIVE, clean_criteria, compatibility, recommend, suggest
from .recovery import router as recovery_router
from .required import REQUIRED, missing_required
from .stats import router as stats_router
from .signup import get_identity_agent, router as signup_router  # noqa: F401  (get_identity_agent réexporté pour les tests)

router = APIRouter(tags=["accounts"])
router.include_router(signup_router)
router.include_router(recovery_router)
router.include_router(profile_router)
router.include_router(appointments_router)
router.include_router(stats_router)


# ---------- Authentification ----------
class ConsultantRegisterBody(BaseModel):
    email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=254)
    password: str = Field(min_length=10, max_length=128)
    full_name: str = Field(min_length=1, max_length=120)
    role: Literal["candidate", "consultant"] = "consultant"
    invitation: str = Field(default="", max_length=128)


class LoginBody(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


@router.post("/auth/register", status_code=201)
def register_consultant(body: ConsultantRegisterBody, db: Session = Depends(get_session)):
    """Comptes consultants uniquement (code d'invitation). Les candidats passent par /auth/signup."""
    if body.role != "consultant":
        raise HTTPException(403, "Un compte candidat se crée avec la vérification d'identité (CIN + webcam).")
    invite = os.environ.get("CONSULTANT_INVITE", "")
    if not invite or not hmac.compare_digest(invite.encode(), body.invitation.encode()):
        raise HTTPException(403, "Un code d'invitation valide est requis pour un compte consultant.")
    email = body.email.strip().lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "Cette adresse est déjà utilisée.")
    user = User(email=email, full_name=body.full_name.strip(), role="consultant", identity_status="n/a",
                email_verified=True, password_hash=security.hash_password(body.password))
    db.add(user)
    db.flush()
    audit(db, user.id, "register", "consultant")
    return public(user)


@router.post("/auth/login")
def login(body: LoginBody, response: Response, db: Session = Depends(get_session)):
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    now = datetime.now(timezone.utc)
    if user and user.locked_until:
        until = user.locked_until if user.locked_until.tzinfo else user.locked_until.replace(tzinfo=timezone.utc)
        if until > now:
            raise HTTPException(429, "Trop d'essais. Réessayez dans quelques minutes.")
    ok = security.verify_password(body.password, user.password_hash if user else DUMMY_HASH)
    if not user or not ok:
        if user:
            user.failed_attempts += 1
            if user.failed_attempts >= security.MAX_FAILED:
                user.locked_until = now + timedelta(minutes=security.LOCK_MINUTES)
                user.failed_attempts = 0
                audit(db, user.id, "lockout")
            db.commit()
        raise HTTPException(401, "Adresse ou mot de passe incorrect.")
    if user.role == "candidate" and email_confirmation_required() and not user.email_verified:
        raise HTTPException(403, "Confirmez d'abord votre adresse email (lien envoyé à l'inscription).")
    user.failed_attempts, user.locked_until = 0, None
    audit(db, user.id, "login")
    start_session(response, user)
    return public(user)


@router.post("/auth/logout", status_code=204)
def logout(response: Response):
    response.delete_cookie(security.COOKIE)


@router.get("/auth/me")
def me(user: User = Depends(current_user)):
    return public(user)


class ProfileBody(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    passport: str | None = Field(default=None, max_length=20)

    @field_validator("passport")
    @classmethod
    def check_passport(cls, v):
        return clean_passport(v) if v else None


@router.patch("/auth/me")
def update_profile(body: ProfileBody, user: User = Depends(current_user), db: Session = Depends(get_session)):
    """Le candidat complète son profil. La CIN ne se change pas (liée à la vérification d'identité)."""
    if body.full_name:
        user.full_name = body.full_name.strip()
    if body.passport:
        if user.role != "candidate":
            raise HTTPException(403, "Le passeport concerne les comptes candidats.")
        user.passport_enc = security.encrypt(body.passport)
    audit(db, user.id, "profile_update")
    return public(user)


# ---------- Demandes d'immigration (candidat) ----------
@router.get("/requests/form-options")
def request_form_options(user: User = Depends(require("candidate"))):
    return {"common": COMMON, "by_motive": BY_MOTIVE, "required": REQUIRED, "pathways": form_pathways()}


class OrientationBody(BaseModel):
    region: str = Field(default="", max_length=20)
    language: str = Field(default="", max_length=10)
    contact: str = Field(default="", max_length=10)
    adapt: str = Field(default="", max_length=5)


@router.post("/requests/orientation")
def orientation(body: OrientationBody, user: User = Depends(require("candidate"))):
    return suggest(body.model_dump())


class InterviewBody(BaseModel):
    answers: list[str] = Field(default_factory=list, max_length=24)
    confirmed: bool = False

    @field_validator("answers")
    @classmethod
    def limit_answers(cls, answers):
        if any(len(answer) > 1500 for answer in answers):
            raise ValueError("Une réponse doit faire au maximum 1 500 caractères.")
        return answers


@router.post("/requests/orientation/interview")
def orientation_interview(body: InterviewBody, user: User = Depends(require("candidate"))):
    return interview(body.answers, body.confirmed)


class RequestBody(BaseModel):
    motive: Literal["study", "work", "family", "skilled_work", "entrepreneur", "visit", "protection", "other"]
    destination: str = Field(pattern=r"^[A-Z]{2}$")
    profile: dict = Field(default_factory=dict)
    passport: str | None = Field(default=None, max_length=20)  # facultatif, peut être ajouté ici
    profile_document_ids: list[int] = Field(default_factory=list, max_length=MAX_DOCUMENTS)  # documents repris du profil
    save_to_profile: bool = False  # le candidat choisit de garder ses réponses pour les prochaines demandes

    @field_validator("profile")
    @classmethod
    def check_extraction(cls, profile):
        from ..dossier.documents import Specimen

        if "extracted_document" in profile:
            profile["extracted_document"] = Specimen.model_validate(profile["extracted_document"]).model_dump(mode="json")
        return profile

    @field_validator("passport")
    @classmethod
    def check_passport(cls, v):
        return clean_passport(v) if v else None


def serialize(r: ImmigrationRequest) -> dict:
    return {"id": r.id, "user_id": r.user_id, "motive": r.motive, "destination": r.destination, "status": r.status,
            "profile": r.profile, "recommendation": r.recommendation, "created_at": r.created_at.isoformat(),
            "original_pdf": {"filename": r.original_pdf.filename} if r.original_pdf else None,
            "documents": [serialize_document(d) for d in r.documents],
            "decisions": [{"decision": d.decision, "reason": d.reason, "created_at": d.created_at.isoformat()}
                          for d in r.decisions]}


@router.post("/requests", status_code=201)
def create_request(body: RequestBody, user: User = Depends(require("candidate")), db: Session = Depends(get_session)):
    return save_request(body, user, db)


@router.post("/requests/with-pdf", status_code=201)
def create_request_with_pdf(payload: str = Form(), pdf: UploadFile = File(),
                            user: User = Depends(require("candidate")), db: Session = Depends(get_session)):
    from ..dossier.documents import MAX_BYTES, extract_fields

    if user.identity_status != "verified":
        raise HTTPException(403, "Votre identité doit d'abord être vérifiée.")
    try:
        body = RequestBody.model_validate_json(payload)
    except ValidationError as error:
        raise HTTPException(422, "Les données de la demande sont invalides.") from error
    extracted = body.profile.get("extracted_document")
    if body.motive != "study" or body.destination != "CA" or not extracted:
        raise HTTPException(422, "Le PDF original doit accompagner une pièce lue dans un dossier Canada–Études.")
    if pdf.content_type != "application/pdf":
        raise HTTPException(415, "Le format du document original doit être PDF.")
    content = pdf.file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "Le fichier dépasse la limite de 2 Mio.")
    try:
        extract_fields(content, extracted["document_type"], "application/pdf")
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    filename = (pdf.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    filename = "".join(char for char in filename if char.isprintable())
    filename = filename[:-4][:251] + ".pdf" if filename.lower().endswith(".pdf") and len(filename) > 4 else "original.pdf"
    return save_request(body, user, db, RequestPdf(filename=filename, content=content))


@router.post("/requests/with-documents", status_code=201)
def create_with_documents(payload: str = Form(), files: list[UploadFile] = File(),
                          user: User = Depends(require("candidate")), db: Session = Depends(get_session)):
    from ..dossier.documents import MAX_BYTES, MEDIA_TYPES, Specimen, extract_fields

    if user.identity_status != "verified":
        raise HTTPException(403, "Identité non vérifiée.")
    try:
        body = RequestBody.model_validate_json(payload)
    except ValidationError as error:
        raise HTTPException(422, "Demande invalide.") from error
    pieces = body.profile.pop("extracted_documents", None)
    if ((body.destination, body.motive) != ("CA", "study") or not isinstance(pieces, list)
            or not 1 <= len(files) == len(pieces) <= 6):
        raise HTTPException(422, "Joignez une à six pièces lues pour Canada–Études.")
    originals, readings = [], []
    for file, piece in zip(files, pieces):
        content = file.file.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise HTTPException(413, "Limite de 2 Mio par pièce.")
        if file.content_type not in MEDIA_TYPES:
            raise HTTPException(415, "Format non pris en charge.")
        try:
            declared = Specimen.model_validate(piece)
            detected = extract_fields(content, declared.document_type, file.content_type)
        except ValueError as error:
            raise HTTPException(422, "Pièce invalide ou illisible.") from error
        if not any(f.value for f in detected.fields):
            raise HTTPException(422, "Aucun champ reconnu dans la pièce.")
        for field in declared.fields:
            field.reviewed_by_human = False
        readings.append(declared.model_dump(mode="json"))
        originals.append(RequestDocument(kind=declared.document_type, filename=clean_filename(file.filename),
                                         media_type=file.content_type, content=content))
    return save_request(body, user, db, batch=(originals, readings))


def save_request(body: RequestBody, user: User, db: Session, original_pdf: RequestPdf | None = None,
                 batch: tuple[list[RequestDocument], list[dict]] | None = None) -> dict:
    if user.identity_status != "verified":
        raise HTTPException(403, "Votre identité doit d'abord être vérifiée.")
    if missing := missing_required(body.motive, body.profile):
        raise HTTPException(422, f"Champs obligatoires à remplir : {', '.join(missing)}.")
    documents = copy_documents(db, user, body.profile_document_ids)
    if body.passport:
        user.passport_enc = security.encrypt(body.passport)
    if body.save_to_profile:
        try:
            merge_into_profile(db, user, clean_values(body.profile))
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
    try:
        if "criteria" in body.profile:
            body.profile["criteria"] = clean_criteria(body.motive, body.destination, body.profile)
        rec = recommend(body.motive, body.destination, body.profile)
    except ValueError as error:
        raise HTTPException(422, f"Profil invalide : {error}") from error
    profile = {key: value for key, value in body.profile.items() if key != "supplements"}
    profile.pop("extracted_documents", None)
    if batch:
        originals, readings = batch
        documents = originals + documents
        profile["extracted_documents"] = readings
    req = ImmigrationRequest(user_id=user.id, motive=body.motive, destination=body.destination,
                             profile=profile, recommendation=rec, original_pdf=original_pdf,
                             documents=documents)
    db.add(req)
    db.flush()
    audit(db, user.id, "request_created", f"{req.id}")
    return serialize(req)


@router.get("/requests")
def my_requests(user: User = Depends(require("candidate")), db: Session = Depends(get_session)):
    rows = db.scalars(select(ImmigrationRequest).where(ImmigrationRequest.user_id == user.id).order_by(ImmigrationRequest.id.desc()))
    return [serialize(r) for r in rows]


class SupplementBody(BaseModel):
    message: str = Field(min_length=3, max_length=2500)


@router.post("/requests/{request_id}/supplement")
def supplement_request(request_id: int, body: SupplementBody, user: User = Depends(require("candidate")),
                       db: Session = Depends(get_session)):
    message = body.message.strip()
    if len(message) < 3:
        raise HTTPException(422, "Précisez les informations complémentaires.")
    req = db.scalar(select(ImmigrationRequest).where(
        ImmigrationRequest.id == request_id, ImmigrationRequest.user_id == user.id
    ).with_for_update())
    if req is None:
        raise HTTPException(404, "Demande introuvable.")
    if req.status != "needs_info":
        raise HTTPException(409, "Cette demande n’attend pas de complément.")
    previous = req.profile.get("supplements")
    profile = {**req.profile, "supplements": [*(previous if isinstance(previous, list) else []), message]}
    updated = db.query(ImmigrationRequest).filter_by(
        id=req.id, user_id=user.id, status="needs_info"
    ).update({"profile": profile, "status": "awaiting_review"})
    if not updated:
        raise HTTPException(409, "Cette demande a déjà changé d’état.")
    audit(db, user.id, "request_supplemented", str(req.id))
    db.flush()
    return serialize(req)


# ---------- Consultant : examine les demandes et décide ----------
class DecisionBody(BaseModel):
    decision: Literal["approved", "rejected", "needs_info"]
    reason: str = Field(min_length=3, max_length=2000)


def confirmed_results(db: Session) -> dict[int, list[dict]]:
    """Critères recalculés après une relecture validée par un consultant : {demande: résultats}. La plus récente gagne."""
    tasks = db.scalars(select(OrchestrationTask).where(OrchestrationTask.status == "draft_ready").order_by(OrchestrationTask.decided_at))
    return {task.state["request_id"]: task.report["dossier"]["assessment"]["results"] for task in tasks
            if task.state.get("request_id") and (task.report or {}).get("dossier")}


def for_consultant(r: ImmigrationRequest, confirmed: dict[int, list[dict]]) -> dict:
    score = compatibility(confirmed.get(r.id) or (r.recommendation or {}).get("results") or [])
    return {**serialize(r), "compatibility": {**score, "confirmed": r.id in confirmed} if score else None}


@router.get("/consultant/requests")
def consultant_list(status: str | None = None, user: User = Depends(require("consultant")), db: Session = Depends(get_session)):
    q = select(ImmigrationRequest).order_by(ImmigrationRequest.id)
    if status:
        q = q.where(ImmigrationRequest.status == status)
    confirmed = confirmed_results(db)
    return [for_consultant(r, confirmed) for r in db.scalars(q)]


@router.get("/consultant/requests/{request_id}/original-pdf")
def consultant_original_pdf(request_id: int, user: User = Depends(require("consultant")),
                            db: Session = Depends(get_session)):
    pdf = db.get(RequestPdf, request_id)
    if pdf is None:
        raise HTTPException(404, "Aucun PDF original pour cette demande.")
    return file_response(pdf.filename, "application/pdf", pdf.content)


@router.get("/consultant/requests/{request_id}/documents/{document_id}")
def consultant_document(request_id: int, document_id: int, user: User = Depends(require("consultant")),
                        db: Session = Depends(get_session)):
    document = db.get(RequestDocument, document_id)
    if document is None or document.request_id != request_id:
        raise HTTPException(404, "Document introuvable pour cette demande.")
    return file_response(document.filename, document.media_type, document.content)


@router.post("/consultant/requests/{request_id}/decision")
def consultant_decide(request_id: int, body: DecisionBody, user: User = Depends(require("consultant")),
                      db: Session = Depends(get_session)):
    req = db.get(ImmigrationRequest, request_id)
    if req is None:
        raise HTTPException(404, "Demande introuvable.")
    if req.status in {"approved", "rejected"}:
        raise HTTPException(409, "Cette demande est déjà clôturée.")
    db.add(Decision(request_id=req.id, consultant_id=user.id, decision=body.decision, reason=body.reason.strip()))
    req.status = body.decision
    audit(db, user.id, "decision", f"{req.id}:{body.decision}")
    db.flush()
    db.refresh(req)
    return serialize(req)
