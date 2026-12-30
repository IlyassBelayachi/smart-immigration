"""Tables de la base de données."""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20))  # candidate | consultant
    # Candidats seulement : pending_identity -> verified | resubmit_requested
    identity_status: Mapped[str] = mapped_column(String(30), default="pending_identity")
    cin_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)  # unicité
    cin_enc: Mapped[str | None] = mapped_column(Text, nullable=True)       # CIN chiffrée
    passport_enc: Mapped[str | None] = mapped_column(Text, nullable=True)  # facultatif, ajouté plus tard
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class IdentityDocument(Base):
    __tablename__ = "identity_documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # profile_photo | cin
    filename: Mapped[str] = mapped_column(String(255))
    media_type: Mapped[str] = mapped_column(String(50))
    content: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class IdentityCheck(Base):
    """Trace de chaque passage de l'agent de vérification d'identité."""
    __tablename__ = "identity_checks"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    agent: Mapped[str] = mapped_column(String(60))
    outcome: Mapped[str] = mapped_column(String(30))  # verified | resubmit
    reasons: Mapped[list] = mapped_column(JSON, default=list)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ImmigrationRequest(Base):
    __tablename__ = "immigration_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    motive: Mapped[str] = mapped_column(String(40))
    destination: Mapped[str] = mapped_column(String(2))
    profile: Mapped[dict] = mapped_column(JSON, default=dict)
    # submitted -> awaiting_review -> approved | rejected | needs_info
    status: Mapped[str] = mapped_column(String(30), default="awaiting_review")
    recommendation: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    decisions: Mapped[list["Decision"]] = relationship(back_populates="request", order_by="Decision.id")
    original_pdf: Mapped["RequestPdf | None"] = relationship(lazy="selectin", cascade="all, delete-orphan")
    documents: Mapped[list["RequestDocument"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="RequestDocument.id")


class CandidateProfile(Base):
    """Réponses que le candidat donne une seule fois ; elles préremplissent ses demandes."""
    __tablename__ = "candidate_profiles"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    values: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class CandidatePassport(Base):
    """Date confirmée par le candidat. Table à part : une base déjà créée la reçoit sans migration. Numéro : users.passport_enc."""
    __tablename__ = "candidate_passports"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    expiry: Mapped[date] = mapped_column(Date)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class ProfileDocument(Base):
    __tablename__ = "profile_documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    filename: Mapped[str] = mapped_column(String(255))
    media_type: Mapped[str] = mapped_column(String(50))
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class RequestDocument(Base):
    """Copie d'un document du profil, figée au moment de l'envoi de la demande."""
    __tablename__ = "request_documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("immigration_requests.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    filename: Mapped[str] = mapped_column(String(255))
    media_type: Mapped[str] = mapped_column(String(50))
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)


class RequestPdf(Base):
    __tablename__ = "request_pdfs"
    request_id: Mapped[int] = mapped_column(ForeignKey("immigration_requests.id"), primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)


class Decision(Base):
    __tablename__ = "decisions"
    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("immigration_requests.id"), index=True)
    consultant_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    decision: Mapped[str] = mapped_column(String(20))  # approved | rejected | needs_info
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    request: Mapped[ImmigrationRequest] = relationship(back_populates="decisions")


class Appointment(Base):
    """Rendez-vous d'une heure. `slot` = heure occupée, unique ; vidée à l'annulation, ce qui libère le créneau.

    Sans paiement (`paid_at` vide), le créneau n'est gardé que jusqu'à `hold_until`.
    """
    __tablename__ = "appointments"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime)  # heure locale, sans fuseau
    slot: Mapped[datetime | None] = mapped_column(DateTime, unique=True, nullable=True)
    topic: Mapped[str] = mapped_column(String(300))
    amount_mad: Mapped[int] = mapped_column(Integer)
    hold_until: Mapped[datetime] = mapped_column(DateTime)  # heure locale
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # heure locale
    payment_ref: Mapped[str] = mapped_column(String(40), default="")
    refunded: Mapped[bool] = mapped_column(Boolean, default=False)
    cancelled_by: Mapped[str | None] = mapped_column(String(20), nullable=True)  # candidate | consultant | system
    cancel_reason: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class OrchestrationTask(Base):
    """Tâche du chef d'orchestre : gardée en base pour survivre au redémarrage pendant la pause humaine."""
    __tablename__ = "orchestration_tasks"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    # waiting_for_human -> draft_ready | completed_without_answer | rejected_by_human
    status: Mapped[str] = mapped_column(String(30), index=True)
    state: Mapped[dict] = mapped_column(JSON, default=dict)  # résultats des agents avant la pause
    waiting: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    report: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(nullable=True)
    action: Mapped[str] = mapped_column(String(60))
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SignupAttempt(Base):
    """Essais d'inscription (pas de compte avant validation) : sert à limiter les essais par CIN et par adresse réseau."""
    __tablename__ = "signup_attempts"
    id: Mapped[int] = mapped_column(primary_key=True)
    key_hash: Mapped[str] = mapped_column(String(64), index=True)
    success: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class UsedChallenge(Base):
    """Un défi webcam ne sert qu'une fois (anti-rejeu)."""
    __tablename__ = "used_challenges"
    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
