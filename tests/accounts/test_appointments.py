"""Rendez-vous : un créneau pris est indisponible pour tous, y compris quand deux candidats cliquent en même temps."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from smart_immigration.accounts import appointments, db as dbm
from smart_immigration.accounts.models import Appointment
from smart_immigration.api import app

from .conftest import login, register_consultant, verified_candidate

NOW = datetime(2027, 1, 6, 10, 30)  # un mercredi
FRIDAY = "2027-01-08T09:00:00"


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(appointments, "local_now", lambda: NOW)


def candidate(email):
    c = TestClient(app)
    verified_candidate(c, email)
    return c


def consultant():
    c = TestClient(app)
    register_consultant(c)
    login(c, "cons@example.com")
    return c


def book(c, start=FRIDAY, topic="Mon visa étudiant"):
    return c.post("/appointments", json={"starts_at": start, "topic": topic})


def pay(c, appointment, card="test_accepted"):
    return c.post(f"/appointments/{appointment['id']}/pay", json={"card": card})


def slots(c, week="2027-01-06"):
    days = c.get("/appointments/slots", params={"week": week}).json()["days"]
    return {s["starts_at"]: s["available"] for d in days for s in d["slots"]}


def test_a_week_has_forty_one_hour_slots_from_monday_to_friday(client):
    week = slots(candidate("a@example.com"))
    starts = [datetime.fromisoformat(s) for s in week]
    assert len(week) == 40 and {s.weekday() for s in starts} == {0, 1, 2, 3, 4} and {s.hour for s in starts} == set(range(8, 16))
    assert not week["2027-01-06T10:00:00"] and week["2027-01-06T11:00:00"]  # le passé n'est pas réservable


def test_a_booked_slot_is_unavailable_for_other_candidates(client):
    first, second = candidate("a@example.com"), candidate("b@example.com")
    assert book(first).status_code == 201
    assert slots(second)[FRIDAY] is False
    refused = book(second)
    assert refused.status_code == 409 and "vient d'être réservé" in refused.json()["detail"]
    assert "a@example.com" not in second.get("/appointments/slots", params={"week": "2027-01-06"}).text
    assert second.get("/appointments/mine").json() == []


def test_the_database_itself_refuses_a_double_booking(client):
    session = next(dbm.get_session())
    start = datetime.fromisoformat(FRIDAY)
    session.add_all([Appointment(user_id=n, starts_at=start, slot=start, topic="x", amount_mad=300, hold_until=start) for n in (1, 2)])
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


@pytest.mark.parametrize("start", ["2027-01-09T09:00:00", "2027-01-08T07:00:00", "2027-01-08T16:00:00", "2027-01-08T09:30:00",
                                   "2027-01-06T10:00:00", "2027-06-01T09:00:00", "2027-01-08T09:00:00Z"])
def test_invalid_times_are_refused(client, start):
    assert book(candidate("a@example.com"), start).status_code == 422


def test_one_upcoming_appointment_then_cancelling_frees_the_slot(client):
    first, second = candidate("a@example.com"), candidate("b@example.com")
    appointment = book(first).json()
    assert book(first, "2027-01-08T10:00:00").status_code == 409
    assert second.post(f"/appointments/{appointment['id']}/cancel").status_code == 404
    assert first.post(f"/appointments/{appointment['id']}/cancel").json()["status"] == "cancelled"
    assert book(second).status_code == 201
    assert first.post(f"/appointments/{appointment['id']}/cancel").status_code == 404


def test_consultant_sees_and_cancels_with_a_reason_shown_to_the_candidate(client):
    c, cons = candidate("a@example.com"), consultant()
    appointment = book(c).json()
    assert cons.get("/consultant/appointments").json() == []  # pas encore payé
    assert pay(c, appointment).status_code == 200
    [seen] = cons.get("/consultant/appointments").json()
    assert seen["candidate"]["email"] == "a@example.com" and seen["topic"] == "Mon visa étudiant"
    url = f"/consultant/appointments/{appointment['id']}/cancel"
    assert cons.post(url, json={"reason": ""}).status_code == 422
    assert cons.post(url, json={"reason": "Jour férié"}).status_code == 200
    assert cons.get("/consultant/appointments").json() == []
    mine = c.get("/appointments/mine").json()[0]
    assert mine["cancel_reason"] == "Jour férié" and mine["refunded"]
    assert c.get("/consultant/appointments").status_code == 403 and book(cons).status_code == 403


def test_payment_of_300_dh_confirms_the_appointment(client):
    c = candidate("a@example.com")
    appointment = book(c).json()
    assert appointment["status"] == "pending_payment" and appointment["amount_mad"] == 300
    refused = pay(c, appointment, "test_refused")
    assert refused.status_code == 402 and c.get("/appointments/mine").json()[0]["status"] == "pending_payment"
    paid = pay(c, appointment).json()
    assert paid["status"] == "confirmed" and paid["payment_ref"].startswith("TEST-")
    assert pay(c, appointment).status_code == 409
    assert pay(candidate("b@example.com"), appointment).status_code == 404


def test_a_real_card_number_is_refused(client):
    c = candidate("a@example.com")
    assert pay(c, book(c).json(), "4000 0000 0000 0000").status_code == 422


def test_an_unpaid_slot_is_released_and_a_paid_one_is_kept(client, monkeypatch):
    first, second = candidate("a@example.com"), candidate("b@example.com")
    unpaid = book(first).json()
    paid = book(second, "2027-01-08T10:00:00").json()
    pay(second, paid)
    monkeypatch.setattr(appointments, "local_now", lambda: NOW + timedelta(minutes=16))
    late = pay(first, unpaid)
    assert late.status_code == 409 and "rien n'a été débité" in late.json()["detail"]
    week = slots(first)
    assert week[FRIDAY] and not week["2027-01-08T10:00:00"]
    assert first.get("/appointments/mine").json()[0]["cancelled_by"] == "system"
    assert book(first).status_code == 201


@pytest.mark.parametrize("start, refunded", [("2027-01-07T11:00:00", True), ("2027-01-07T10:00:00", False)])
def test_candidate_is_refunded_only_24_hours_before(client, start, refunded):
    c = candidate("a@example.com")
    appointment = book(c, start).json()
    pay(c, appointment)
    assert c.post(f"/appointments/{appointment['id']}/cancel").json()["refunded"] is refunded
