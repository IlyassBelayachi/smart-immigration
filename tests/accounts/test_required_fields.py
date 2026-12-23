"""Champs obligatoires : une demande incomplète n'est jamais enregistrée, même sans passer par l'interface."""
import pytest

from smart_immigration.accounts.recommend import BY_MOTIVE, COMMON
from smart_immigration.accounts.required import REQUIRED, missing_required

from .conftest import filled, verified_candidate


def test_every_motive_has_required_fields_that_exist_in_its_form():
    assert REQUIRED.keys() == BY_MOTIVE.keys()
    for motive, keys in REQUIRED.items():
        assert keys and set(keys) <= COMMON.keys() | BY_MOTIVE[motive].keys()


@pytest.mark.parametrize("motive", REQUIRED)
def test_complete_request_is_accepted_and_each_missing_field_is_named(client, motive):
    verified_candidate(client)
    labels = COMMON | BY_MOTIVE[motive]
    for key in REQUIRED[motive]:
        refused = client.post("/requests", json={"motive": motive, "destination": "FR", "profile": filled(motive, **{key: "  "})})
        assert refused.status_code == 422 and labels[key] in refused.json()["detail"]
    assert client.get("/requests").json() == []
    assert client.post("/requests", json={"motive": motive, "destination": "FR", "profile": filled(motive)}).status_code == 201


def test_currency_without_amount_is_empty_but_zero_is_an_answer():
    assert missing_required("study", filled("study", budget=" MAD")) == ["Fonds disponibles et devise"]
    assert missing_required("work", filled("work", budget="0 MAD", experience="0 ans")) == []


def test_official_criteria_stay_optional(client):
    verified_candidate(client)
    r = client.post("/requests", json={"motive": "study", "destination": "CA", "profile": filled("study")})
    assert r.status_code == 201 and r.json()["recommendation"]["counts"]["UNKNOWN"] > 0


def test_form_receives_the_required_list(client):
    verified_candidate(client)
    assert client.get("/requests/form-options").json()["required"]["protection"] == ["project_description", "nationality", "residence"]
