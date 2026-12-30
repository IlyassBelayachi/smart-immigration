"""Le LLM est remplace par un faux : ces tests verifient ce que le code autour accepte et refuse."""
import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from smart_immigration.api import app
from smart_immigration.knowledge import routes
from smart_immigration.knowledge.controller import Statement, check_statements, review
from smart_immigration.knowledge.evaluate import evaluate_french
from smart_immigration.knowledge.llm import LLMError, OllamaLLM, get_llm
from smart_immigration.knowledge.qa import answer
from smart_immigration.knowledge.researcher import research
from smart_immigration.knowledge.retrieval import LexicalIndex, load_chunks

FR = "Combien coûtent les frais SEVIS pour un étudiant F-1 ?"
EN = "How much is the SEVIS fee for an F-1 student?"
QUOTE = ("The I-901 SEVIS fee is 350 US dollars for students in F-1, F-3, M-1 and M-3 status and 220 US dollars "
         "for J-1 exchange visitors.")
GOOD = {"text": "Les frais SEVIS sont de 350 dollars pour un étudiant F-1.", "source": 0, "quote": QUOTE}  # 0 : le faux LLM met le bon numero


def passage_number(prompt, text=QUOTE):
    return int(re.findall(r"^\[(\d+)\]", prompt[:prompt.index(text)], re.MULTILINE)[-1])


class FakeLLM:
    model = "faux-llm"

    def __init__(self, english=EN, statements=(GOOD,), answered=True, fail_on=None, synonyms=(), doubted=None):
        self.doubted = doubted
        self.synonyms = list(synonyms)
        self.english, self.statements, self.answered, self.fail_on = english, list(statements), answered, fail_on
        self.calls = []

    def status(self):
        return "ready"

    def chat_json(self, system, user, schema):
        step = next(name for key, name in {"question_en": "translate", "statements": "write", "supported": "verify"}.items()
                    if key in schema["properties"])
        self.calls.append((step, user))
        if step == self.fail_on:
            raise LLMError("panne")
        if step == "verify":
            return {"supported": self.doubted is None or self.doubted not in user}
        if step == "translate":
            return {"question_en": self.english, "synonyms": self.synonyms}
        return {"answered": self.answered, "statements": [
            {**s, "source": s["source"] or passage_number(user)} if "source" in s else s for s in self.statements]}


@pytest.fixture(scope="module")
def index():
    return LexicalIndex(load_chunks())


def ask(index, llm, question=FR, country="US"):
    r = research(index, question, 3, country, llm=llm)
    return r, r.retrieval["llm"], review(r, country)


def test_french_question_is_understood_and_answered_in_french(index):
    assert QUOTE in answer(index, FR, country="US").answer  # sans LLM : extrait officiel, en anglais
    r, trace, verdict = ask(index, FakeLLM())
    assert r.answered and re.fullmatch(re.escape(GOOD["text"]) + r" \[\d\]", r.answer) and r.question == FR
    assert trace["status"] == "written" and trace["model"] == "faux-llm"
    assert verdict.status == "ok"
    assert len(r.evidence) == 1 and QUOTE in r.evidence[0].excerpt  # seule la source citee est montree


def test_without_llm_the_answer_is_unchanged(index):
    assert research(index, EN, 3, "US") == answer(index, EN, 3, "US")


@pytest.mark.parametrize("bad, why", [
    ({"text": "Les frais SEVIS sont de 777 dollars."}, "777"),
    ({"text": "Les frais SEVIS sont de 350 euros."}, "euro"),
    ({"text": "Les frais SEVIS ne sont pas de 350 dollars."}, "negation"),
    ({"text": "Il faut payer quatre fois."}, "4"),
    ({"quote": "The SEVIS fee is waived for all Moroccan students."}, "citation"),
    ({"quote": "The I-901"}, "citation"),
    ({"source": 9}, "source inconnue"),
])
def test_unproven_text_is_rejected_and_replaced_by_an_official_extract(index, bad, why):
    r, trace, verdict = ask(index, FakeLLM(statements=[{**GOOD, **bad}]))
    assert trace["status"] == "rejected" and why in trace["problems"][0]
    assert r.answer and r.answer in r.evidence[0].excerpt and verdict.status == "ok"
    assert (r.answer == QUOTE) == ("text" in bad)  # citation exacte : on la montre ; sinon le premier extrait

    # Sans la premiere phrase, qui porte la reponse, on ne montre pas le reste.
    _, trace, _ = ask(index, FakeLLM(statements=[{**GOOD, **bad}, GOOD]))
    assert trace["status"] == "rejected"

    # Une autre phrase prouvee est gardee, et le retrait est signale.
    r, trace, verdict = ask(index, FakeLLM(statements=[GOOD, {**GOOD, **bad}]))
    assert trace["status"] == "written" and why in trace["problems"][0]
    assert r.answer == GOOD["text"] + " [1]" and verdict.status == "ok"


@pytest.mark.parametrize("quote, text, accepted", [
    ("can enter no more than 30 days early", "peut entrer au plus 30 jours avant", True),
    ("can enter no more than 30 days early", "peut entrer au plus tard 30 jours avant", False),
    ("needs at least 11,904 euros", "il faut au moins 11 904 euros", True),
    ("needs at least 11,904 euros", "il faut au maximum 11 904 euros", False),
    ("A spouse aged 18 or over can be reunited", "Un époux de 18 ans ou plus peut venir", True),
    ("a national of a non-EU country may stay", "un ressortissant hors UE peut rester", True),
    ("The fee cannot be paid at the port of entry", "Les frais se paient à la frontière", False),
    ("The fee can be paid at the port of entry", "Les frais ne se paient pas à la frontière", False),
])
def test_negation_and_limits(index, quote, text, accepted):
    source = answer(index, EN, country="US").evidence[0].model_copy(update={"excerpt": quote})
    assert (not check_statements([Statement(text=text, source=1, quote=quote)], [source])) == accepted


def test_synonyms_widen_the_search(index):
    question = "Mon mari peut-il me rejoindre en Allemagne ?"
    llm = FakeLLM(english="Can my husband join me in Germany?", synonyms=["spouse"], answered=False, statements=())
    research(index, question, 3, "DE", llm=llm)
    assert "spouse" in llm.calls[-1][1] and llm.calls[-1][0] == "write"


def test_second_reading_can_only_remove_a_sentence(index):
    wrong = {**GOOD, "text": "Tous les étudiants F-1 peuvent travailler."}
    r, trace, _ = ask(index, FakeLLM(statements=[GOOD, wrong], doubted="travailler"))
    assert r.answer == GOOD["text"] + " [1]" and "relecture" in trace["problems"][0]
    r, trace, _ = ask(index, FakeLLM(statements=[wrong], doubted="travailler"))
    assert trace["status"] == "rejected" and r.answer == QUOTE


def test_text_changed_after_the_check_is_blocked(index):
    r, _, _ = ask(index, FakeLLM())
    r.answer = r.answer.replace("350", "220")
    assert review(r, "US").status == "blocked"


def test_llm_never_writes_when_the_search_finds_nothing(index):
    llm = FakeLLM(english="What is the best restaurant in Casablanca?")
    r, trace, _ = ask(index, llm, "Quel est le meilleur restaurant de Casablanca ?")
    assert not r.answered and trace["status"] == "abstained"
    assert [step for step, _ in llm.calls] == ["translate"]


def test_llm_abstains_when_passages_do_not_answer(index):
    r, trace, verdict = ask(index, FakeLLM(answered=False, statements=[]))
    assert not r.answered and r.evidence == [] and r.abstention_reason
    assert trace["status"] == "abstained" and verdict.status == "ok"


def test_translation_that_loses_an_acronym_is_ignored(index):
    r, trace, _ = ask(index, FakeLLM(english="How much is the student fee?"))
    assert trace["search_question"] is None and "SEVIS" in r.evidence[0].excerpt  # la recherche sans LLM prend le relais


def test_question_about_another_country_never_reaches_the_llm(index):
    llm = FakeLLM()
    r = research(index, "Quel est le salaire minimum pour la Carte bleue en Allemagne ?", 3, "ES", llm=llm)
    assert not r.answered and llm.calls == []


@pytest.mark.parametrize("step", ["translate", "write", "verify"])
def test_llm_failure_falls_back_to_the_extract(index, step):
    r, trace, verdict = ask(index, FakeLLM(fail_on=step), EN)
    assert r.answered and r.answer == answer(index, EN, country="US").answer
    assert trace["status"] == "unavailable" and verdict.status == "ok"


def test_malformed_llm_output_falls_back_to_the_extract(index):
    r, trace, _ = ask(index, FakeLLM(statements=[{"text": "ok"}]), EN)
    assert r.answered and trace["status"] == "unavailable"


def test_controlled_route_uses_the_llm_and_plain_route_does_not(monkeypatch):
    monkeypatch.setattr(routes, "get_llm", lambda: FakeLLM())
    client = TestClient(app)
    controlled = client.post("/ask/controlled", json={"question": FR, "country": "US"}).json()
    assert controlled["response"]["answer"].startswith("Les frais SEVIS")
    assert client.post("/ask", json={"question": FR, "country": "US"}).json()["answer"].startswith("The I-901")
    health = client.get("/health").json()
    assert (health["llm"], health["llm_status"]) == ("faux-llm", "ready")


def test_health_says_when_the_llm_is_off(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    health = TestClient(app).get("/health").json()
    assert (health["llm"], health["llm_status"]) == (None, "off")


def test_vague_question_reaches_the_llm_with_the_right_passages(index):
    question = "liste moi les documents demandées"
    llm = FakeLLM(english="What documents are required?", synonyms=["papers", "forms"], answered=False, statements=())
    research(index, question, 3, "FR", llm=llm)
    assert llm.calls[-1][0] == "write" and "passport" in llm.calls[-1][1]


# ---------- Ollama ----------
def ollama(handler):
    return OllamaLLM("m", "http://ollama.test", transport=httpx.MockTransport(handler))


def test_ollama_request_and_reply():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content), path=request.url.path)
        return httpx.Response(200, json={"message": {"content": '{"a": 1}'}})

    assert ollama(handler).chat_json("sys", "question", {"type": "object"}) == {"a": 1}
    assert seen["path"] == "/api/chat" and seen["stream"] is False and seen["format"] == {"type": "object"}
    assert seen["options"]["temperature"] == 0


def _refused(request):
    raise httpx.ConnectError("refused")


@pytest.mark.parametrize("handler, expected", [
    (lambda r: httpx.Response(200, json={"models": [{"name": "m:latest"}]}), "ready"),
    (lambda r: httpx.Response(200, json={"models": [{"name": "autre:4b"}]}), "model_missing"),
    (_refused, "unreachable"),
])
def test_ollama_status(handler, expected):
    assert ollama(handler).status() == expected


@pytest.mark.parametrize("handler", [
    _refused,
    lambda r: httpx.Response(404, json={"error": "model not found"}),
    lambda r: httpx.Response(200, json={"message": {"content": "pas du json"}}),
    lambda r: httpx.Response(200, json={"message": {"content": "[1]"}}),
])
def test_ollama_problems_become_llm_error(handler):
    with pytest.raises(LLMError):
        ollama(handler).chat_json("s", "u", {})


def test_llm_is_off_by_default_and_unknown_provider_is_refused(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    assert get_llm() is None
    monkeypatch.setenv("LLM_PROVIDER", "autre")
    with pytest.raises(ValueError):
        get_llm()


def test_french_evaluation_separates_good_source_and_abstention(index):
    questions = [{"q": FR, "country": "US", "expect": "us-ice-i901-faq"}, {"q": FR, "country": "CA", "expect": None}]
    assert evaluate_french(index, questions, None)["bonne source"] == "1/1"
    result = evaluate_french(index, questions, FakeLLM())
    assert result["bonne source"] == "1/1" and result["abstentions correctes"] == "1/1"
    assert result["reponses redigees par le LLM"] == 1
