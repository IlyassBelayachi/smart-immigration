"""Rendez-vous d'une heure entre un candidat et un consultant, du lundi au vendredi de 8h à 16h.

- Un créneau pris est indisponible pour tous : la base refuse deux rendez-vous actifs à la même heure (colonne `slot` unique).
- La consultation se paie en ligne (paiement simulé, voir payments.py). Le créneau est gardé quelques minutes, puis libéré sans paiement.
- Remboursement si le consultant annule, ou si le candidat annule assez tôt (REFUND_NOTICE).
- Les heures sont celles de l'ordinateur qui fait tourner l'application (heure du Maroc pour la démo), sans fuseau.
- Les jours fériés ne sont pas connus : le consultant annule si besoin, avec un motif que le candidat voit.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import payments
from .common import audit, require
from .db import get_session
from .models import Appointment, User

router = APIRouter(tags=["rendez-vous"])
FIRST_HOUR, LAST_HOUR = 8, 16  # dernier rendez-vous : 15h-16h
HOURS = range(FIRST_HOUR, LAST_HOUR)
MAX_DAYS_AHEAD = 60
HOLD = timedelta(minutes=15)
REFUND_NOTICE = timedelta(hours=24)


def local_now() -> datetime:
    return datetime.now()


def slot_problem(start: datetime, now: datetime) -> str | None:
    """Pourquoi cette heure n'est pas réservable, ou None."""
    if start.tzinfo or start != start.replace(minute=0, second=0, microsecond=0) or start.hour not in HOURS:
        return "Les rendez-vous durent une heure, entre 8h et 16h."
    if start.weekday() > 4:
        return "Les rendez-vous ont lieu du lundi au vendredi."
    if start <= now:
        return "Ce créneau est déjà passé."
    if start.date() > now.date() + timedelta(days=MAX_DAYS_AHEAD):
        return f"Réservez au maximum {MAX_DAYS_AHEAD} jours à l'avance."
    return None


def view(a: Appointment) -> dict:
    return {"id": a.id, "starts_at": a.starts_at.isoformat(), "ends_at": (a.starts_at + timedelta(hours=1)).isoformat(),
            "topic": a.topic, "status": "cancelled" if a.slot is None else "confirmed" if a.paid_at else "pending_payment",
            "amount_mad": a.amount_mad, "hold_until": a.hold_until.isoformat(), "payment_ref": a.payment_ref,
            "refund_until": (a.starts_at - REFUND_NOTICE).isoformat(), "refunded": a.refunded,
            "cancelled_by": a.cancelled_by, "cancel_reason": a.cancel_reason}


def release_unpaid(db: Session) -> None:
    """Libère les créneaux réservés mais pas payés à temps. Appelé avant chaque lecture : pas besoin de tâche de fond."""
    db.execute(update(Appointment).where(Appointment.slot.is_not(None), Appointment.paid_at.is_(None), Appointment.hold_until <= local_now())
               .values(slot=None, cancelled_by="system", cancel_reason="Paiement non reçu à temps."))


def _upcoming(db: Session, user: User) -> Appointment | None:
    return db.scalar(select(Appointment).where(Appointment.user_id == user.id, Appointment.slot > local_now()))


def _cancel(db: Session, appointment: Appointment | None, by: User, reason: str = "") -> dict:
    if appointment is None or appointment.slot is None:
        raise HTTPException(404, "Rendez-vous introuvable ou déjà annulé.")
    if appointment.starts_at <= local_now():
        raise HTTPException(409, "Ce rendez-vous est déjà passé.")
    if appointment.paid_at and (by.role == "consultant" or local_now() <= appointment.starts_at - REFUND_NOTICE):
        payments.refund(appointment.payment_ref)
        appointment.refunded = True
        audit(db, by.id, "appointment_refunded", str(appointment.id))
    appointment.slot, appointment.cancelled_by, appointment.cancel_reason = None, by.role, reason
    audit(db, by.id, "appointment_cancelled", str(appointment.id))
    db.flush()
    return view(appointment)


# ---------- Candidat ----------
@router.get("/appointments/slots")
def week_slots(week: date | None = None, user: User = Depends(require("candidate")), db: Session = Depends(get_session)):
    """Les 40 créneaux de la semaine de `week`. On dit seulement libre ou non, jamais qui a réservé."""
    now = local_now()
    if week is None:  # le week-end, on montre directement la semaine suivante
        week = now.date() + timedelta(days=2 if now.weekday() > 4 else 0)
    if abs((week - now.date()).days) > 366:
        raise HTTPException(422, "Semaine trop éloignée.")
    release_unpaid(db)
    monday = week - timedelta(days=week.weekday())
    begin = datetime.combine(monday, time())
    taken = set(db.scalars(select(Appointment.slot).where(Appointment.slot >= begin, Appointment.slot < begin + timedelta(days=7))))
    days = [monday + timedelta(days=n) for n in range(5)]
    starts = [[datetime.combine(day, time(hour)) for hour in HOURS] for day in days]
    return {"week": monday.isoformat(), "fee_mad": payments.CONSULTATION_FEE_MAD, "last_day": (now.date() + timedelta(days=MAX_DAYS_AHEAD)).isoformat(),
            "days": [{"date": day.isoformat(), "slots": [
                {"starts_at": s.isoformat(), "available": s not in taken and slot_problem(s, now) is None} for s in row]}
                for day, row in zip(days, starts)]}


@router.get("/appointments/mine")
def my_appointments(user: User = Depends(require("candidate")), db: Session = Depends(get_session)):
    release_unpaid(db)
    rows = db.scalars(select(Appointment).where(Appointment.user_id == user.id).order_by(Appointment.starts_at.desc()).limit(20))
    return [view(a) for a in rows]


class BookingBody(BaseModel):
    starts_at: datetime
    topic: str = Field(min_length=3, max_length=300)

    @field_validator("topic")
    @classmethod
    def check_topic(cls, value):
        if len(value.strip()) < 3:
            raise ValueError("Indiquez le sujet du rendez-vous.")
        return value.strip()


@router.post("/appointments", status_code=201)
def book(body: BookingBody, user: User = Depends(require("candidate")), db: Session = Depends(get_session)):
    if user.identity_status != "verified":
        raise HTTPException(403, "Votre identité doit d'abord être vérifiée.")
    if problem := slot_problem(body.starts_at, local_now()):
        raise HTTPException(422, problem)
    release_unpaid(db)
    if _upcoming(db, user):
        raise HTTPException(409, "Vous avez déjà un rendez-vous à venir. Annulez-le pour en choisir un autre.")
    appointment = Appointment(user_id=user.id, starts_at=body.starts_at, slot=body.starts_at, topic=body.topic,
                              amount_mad=payments.CONSULTATION_FEE_MAD, hold_until=local_now() + HOLD)
    db.add(appointment)
    try:
        db.flush()  # la contrainte unique tranche si deux candidats cliquent en même temps
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "Ce créneau vient d'être réservé. Choisissez-en un autre.") from error
    audit(db, user.id, "appointment_booked", str(appointment.id))
    return view(appointment)


class PaymentBody(BaseModel):
    card: payments.TestCard


@router.post("/appointments/{appointment_id}/pay")
def pay(appointment_id: int, body: PaymentBody, user: User = Depends(require("candidate")), db: Session = Depends(get_session)):
    release_unpaid(db)
    appointment = db.get(Appointment, appointment_id)
    if appointment is None or appointment.user_id != user.id:
        raise HTTPException(404, "Rendez-vous introuvable.")
    if appointment.slot is None:
        # Réponse normale, pas une exception : la libération du créneau doit être enregistrée.
        return JSONResponse({"detail": "Ce créneau n'est plus réservé. Choisissez-en un autre, rien n'a été débité."}, status_code=409)
    if appointment.paid_at:
        raise HTTPException(409, "Ce rendez-vous est déjà payé.")
    try:
        appointment.payment_ref = payments.charge(body.card, appointment.amount_mad)
    except payments.PaymentRefused as error:
        raise HTTPException(402, "Paiement refusé. Rien n'a été débité, vous pouvez réessayer.") from error
    appointment.paid_at = local_now()
    audit(db, user.id, "appointment_paid", str(appointment.id))
    db.flush()
    return view(appointment)


@router.post("/appointments/{appointment_id}/cancel")
def cancel_mine(appointment_id: int, user: User = Depends(require("candidate")), db: Session = Depends(get_session)):
    appointment = db.get(Appointment, appointment_id)
    return _cancel(db, appointment if appointment and appointment.user_id == user.id else None, user)


# ---------- Consultant ----------
@router.get("/consultant/appointments")
def upcoming_appointments(user: User = Depends(require("consultant")), db: Session = Depends(get_session)):
    """Les rendez-vous payés, à partir d'aujourd'hui."""
    begin = datetime.combine(local_now().date(), time())
    rows = db.execute(select(Appointment, User).join(User, User.id == Appointment.user_id)
                      .where(Appointment.slot >= begin, Appointment.paid_at.is_not(None)).order_by(Appointment.slot))
    return [{**view(a), "candidate": {"full_name": u.full_name, "email": u.email}} for a, u in rows]


class CancelBody(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


@router.post("/consultant/appointments/{appointment_id}/cancel")
def cancel_as_consultant(appointment_id: int, body: CancelBody, user: User = Depends(require("consultant")),
                         db: Session = Depends(get_session)):
    return _cancel(db, db.get(Appointment, appointment_id), user, body.reason.strip())
