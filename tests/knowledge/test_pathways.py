"""Critères des parcours : chaque règle est sourcée, et une donnée absente ou périmée ne donne jamais un verdict."""
from datetime import date

import pytest

from smart_immigration.knowledge.controller import OFFICIAL_HOSTS
from smart_immigration.knowledge.coverage import DOC, coverage, updated_doc
from smart_immigration.knowledge.pathways import (EVALUATORS, add_months, assess_pathway, clean_answers, find_pathway,
                                                  form_pathways, load_pathways, pathway_fields, questions)

TODAY = date(2026, 12, 23)
RULE_KEYS = {"id", "type", "field", "title", "note", "sources", "source_urls", "applies_if", "reference", "months", "minimum",
             "minimum_by", "per", "plus", "alternative", "valid_until", "days", "min_days", "max_months"}


def verdicts(motive, destination, today=TODAY, **answers):
    pathway = find_pathway(motive, destination)
    return {r.rule_id: r.verdict.value for r in assess_pathway(pathway, clean_answers(pathway, answers), today).results}


# ---------- fichiers de règles ----------
def test_every_rule_is_well_formed_and_cites_an_official_page():
    hosts = tuple(host for group in OFFICIAL_HOSTS.values() for host in group) + ("https://eur-lex.europa.eu/",)
    ids = []
    for pathway in load_pathways():
        assert date.fromisoformat(pathway["reviewed"]) <= date.today()
        assert set(pathway_fields(pathway)) <= questions().keys()
        for rule in pathway["rules"]:
            ids.append((pathway["id"], rule["id"]))
            assert set(rule) <= RULE_KEYS and rule["type"] in {*EVALUATORS, "manual"}, rule["id"]
            assert rule["source_urls"] and all(url.startswith(hosts) for url in rule["source_urls"]), rule["id"]
    assert len(ids) == len(set(ids))


def test_a_country_and_motive_have_one_pathway_and_canada_study_stays_in_the_dossier_rules():
    pairs = [(p["motive"], c) for p in load_pathways() for c in p["destinations"]]
    assert len(pairs) == len(set(pairs)) and ("study", "CA") not in pairs


def test_schengen_rules_cover_the_29_countries():
    assert len(set(find_pathway("visit", "NO")["destinations"])) == 29  # « NO » doit rester un texte, pas un booléen YAML
    assert find_pathway("visit", "IE") is None and find_pathway("visit", "CY") is None


def test_every_question_is_used():
    assert {key for p in load_pathways() for key in pathway_fields(p)} == questions().keys()


# ---------- principes ----------
@pytest.mark.parametrize("pathway", load_pathways(), ids=lambda p: p["id"])
def test_no_answer_means_unknown(pathway):
    report = assess_pathway(pathway, {}, TODAY)
    assert report.results and {r.verdict.value for r in report.results} == {"UNKNOWN"}


def test_old_rules_are_no_longer_applied():
    assert verdicts("study", "US", us_i20=True)["US-ST-01"] == "MEETS"
    assert verdicts("study", "US", today=date(2027, 7, 1), us_i20=True)["US-ST-01"] == "UNKNOWN"


def test_expired_amount_is_unknown_but_the_alternative_still_counts():
    new_year = date(2027, 1, 1)
    assert verdicts("study", "DE", de_blocked_funds=20000)["DE-ST-02"] == "MEETS"
    assert verdicts("study", "DE", today=new_year, de_blocked_funds=20000)["DE-ST-02"] == "UNKNOWN"
    assert verdicts("study", "DE", today=new_year, de_other_funding=True)["DE-ST-02"] == "MEETS"


@pytest.mark.parametrize("answers", [{"us_i20": "yes"}, {"us_i20": 1}, {"us_i20": "not_required"}, {"passport_expiry": "31/12/2030"},
                                     {"passport_expiry": 2030}])
def test_wrong_answer_types_are_refused(answers):
    with pytest.raises(ValueError, match="invalide"):
        clean_answers(find_pathway("study", "US"), answers)


@pytest.mark.parametrize("amount", [True, "900", -1, float("nan"), float("inf")])
def test_wrong_amounts_are_refused(amount):
    with pytest.raises(ValueError, match="invalide"):
        clean_answers(find_pathway("study", "FR"), {"fr_funds_monthly": amount})


def test_answers_of_another_pathway_are_dropped():
    assert clean_answers(find_pathway("study", "FR"), {"us_i20": True, "is_adult": True}) == {"is_adult": True}


# ---------- calculs ----------
def test_add_months_keeps_the_last_day_of_short_months():
    assert add_months(date(2026, 11, 30), 3) == date(2027, 2, 28)
    assert add_months(date(2027, 1, 15), -6) == date(2026, 7, 15)
    assert add_months(date(2026, 12, 1), 12) == date(2027, 12, 1)


def test_france_monthly_resources_threshold():
    assert verdicts("study", "FR", fr_funds_monthly=891.80)["FR-ST-06"] == "MEETS"
    assert verdicts("study", "FR", fr_funds_monthly=891.79)["FR-ST-06"] == "DOES_NOT_MEET"


def test_italy_adds_the_return_ticket():
    assert verdicts("study", "IT", it_funds_yearly=10179.85)["IT-ST-03"] == "UNKNOWN"
    assert verdicts("study", "IT", it_funds_yearly=10179.85, it_return_ticket=200)["IT-ST-03"] == "DOES_NOT_MEET"
    assert verdicts("study", "IT", it_funds_yearly=10379.85, it_return_ticket=200)["IT-ST-03"] == "MEETS"


def test_passport_validity_is_counted_from_the_end_of_the_stay():
    assert verdicts("visit", "ES", stay_end="2027-03-10", passport_expiry="2027-06-10")["SC-VI-03"] == "MEETS"
    assert verdicts("visit", "ES", stay_end="2027-03-10", passport_expiry="2027-06-09")["SC-VI-03"] == "DOES_NOT_MEET"


def test_schengen_stay_and_filing_window():
    def check(end, filed):
        found = verdicts("visit", "FR", departure="2027-03-01", stay_end=end, application_date=filed)
        return found["SC-VI-01"], found["SC-VI-02"]

    assert check("2027-05-29", "2027-02-14") == ("MEETS", "MEETS")  # 90 jours, 15 jours avant
    assert check("2027-05-30", "2027-02-15") == ("DOES_NOT_MEET", "DOES_NOT_MEET")
    assert check("2027-02-01", "2026-09-01") == ("UNKNOWN", "MEETS")  # dates inversées : à corriger, pas un refus
    assert check("2027-03-05", "2026-08-31")[1] == "DOES_NOT_MEET"


def test_blue_card_threshold_and_rules_depend_on_the_situation():
    low = dict(de_salary=46000, de_degree=False)
    assert verdicts("skilled_work", "DE", **low)["DE-BC-06"] == "UNKNOWN"
    assert verdicts("skilled_work", "DE", de_blue_card_case="standard", **low)["DE-BC-06"] == "DOES_NOT_MEET"
    young = verdicts("skilled_work", "DE", de_blue_card_case="recent_graduate", **low)
    assert (young["DE-BC-06"], young["DE-BC-03"]) == ("MEETS", "DOES_NOT_MEET") and "DE-BC-05" not in young
    it = verdicts("skilled_work", "DE", de_blue_card_case="it_without_degree", de_it_experience=True, **low)
    assert it["DE-BC-05"] == "MEETS" and "DE-BC-03" not in it


def test_china_asks_for_the_form_that_matches_the_length_of_the_studies():
    long, short = (verdicts("study", "CN", study_over_180_days=value) for value in (True, False))
    assert "CN-ST-01" in long and "CN-ST-02" not in long
    assert "CN-ST-02" in short and "CN-ST-01" not in short


def test_spain_never_concludes_on_an_amount_from_2024():
    found = verdicts("study", "ES", **{key: True for key in pathway_fields(find_pathway("study", "ES"))
                                       if questions()[key]["type"] == "flag"})
    assert found["ES-ST-04"] == "UNKNOWN" and found["ES-ST-01"] == "MEETS"


# ---------- formulaire et tableau ----------
def test_form_receives_labels_and_display_conditions():
    china = next(p for p in form_pathways() if p["id"] == "CN-STUDY")
    by_key = {q["key"]: q for q in china["questions"]}
    assert by_key["cn_jw_form"]["show_if"] == {"field": "study_over_180_days", "in": [True]}
    assert by_key["study_over_180_days"]["show_if"] is None and by_key["passport_expiry"]["label"]


def test_coverage_table_is_up_to_date():
    found = coverage()
    assert found["CA", "study"] == found["US", "study"] == "rules"
    assert found["IT", "protection"] == "answers" and found["US", "work"] == "none"
    text = DOC.read_text(encoding="utf-8")
    assert updated_doc(text) == text, "Relancer : python -m smart_immigration.knowledge.coverage"
