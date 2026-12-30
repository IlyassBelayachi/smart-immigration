"""Chatbot : la conversation est plus libre, mais une regle d'immigration garde toujours sa source."""
import pytest
from fastapi.testclient import TestClient

from smart_immigration.api import app
from smart_immigration.knowledge import routes
from smart_immigration.knowledge.chat import _all_suggestions, is_safe_chat
from smart_immigration.knowledge.llm import LLMError

client = TestClient(app)


class TalkingLLM:
    """Faux LLM : sait seulement converser. Toute etape du Chercheur tombe en panne."""

    model = "faux-llm"

    def __init__(self, reply="C'est normal d'être stressé. Par quoi voulez-vous commencer ?", needs_source=False):
        self.data = {"needs_source": needs_source, "reply": reply}
        self.prompts = []

    def status(self):
        return "ready"

    def chat_json(self, system, user, schema):
        if "needs_source" not in schema["properties"]:
            raise LLMError("panne")
        self.prompts.append(user)
        return self.data


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    monkeypatch.setattr(routes, "get_llm", lambda: None)


def use(monkeypatch, llm):
    monkeypatch.setattr(routes, "get_llm", lambda: llm)
    return llm


def talk(*messages, country=None):
    history, replies = [], []
    for message in messages:
        r = client.post("/chat", json={"message": message, "country": country, "history": history})
        assert r.status_code == 200, r.text
        reply = r.json()
        country = reply["country"]
        history.append({"user": message, "reply": reply["text"], "question": reply["question"]})
        replies.append(reply)
    return replies


def test_the_question_that_started_it_all():
    [reply] = talk("quel type de question que tu pourra repondre", country="SCHENGEN")
    assert reply["kind"] == "chat" and "pages officielles" in reply["text"] and reply["suggestions"]


@pytest.mark.parametrize("message, expected", [("salut", "Bonjour"), ("Merci beaucoup !", "plaisir"), ("au revoir", "revoir")])
def test_politeness_is_answered_at_once(message, expected):
    [reply] = talk(message)
    assert reply["kind"] == "chat" and expected in reply["text"] and not reply["by_ai"]


def test_a_greeting_does_not_hide_the_question():
    [reply] = talk("Bonjour, combien coûte le visa Schengen pour un adulte ?")
    assert reply["kind"] == "answer" and reply["country"] == "SCHENGEN"


def test_a_request_for_help_is_accepted_but_never_hides_a_real_question():
    [general] = talk("tu peux m'aider à organiser mes démarches ?", country="FR")
    assert general["kind"] == "chat" and general["text"].startswith("Oui")
    [precise] = talk("tu peux m'aider ? quels documents pour un visa étudiant", country="FR")
    assert precise["kind"] == "answer"


def test_missing_country_is_asked_then_the_question_is_answered():
    first, second = talk("Quels documents faut-il pour un visa étudiant ?", "France")
    assert first["kind"] == "ask_country" and "FR" in first["choices"]
    assert second["kind"] == "answer" and second["country"] == "FR"
    assert all(e["country"] == "FR" for e in second["response"]["evidence"])


def test_the_schengen_button_works_like_any_country():
    _, second = talk("Combien de temps puis-je rester avec un visa ?", "Espace Schengen")
    assert second["kind"] == "answer" and second["country"] == "SCHENGEN"


def test_follow_up_questions_keep_the_subject():
    replies = talk("Quels documents faut-il pour un visa étudiant ?", "et combien ça coûte ?", "et pour l'Allemagne ?", country="FR")
    assert "visa étudiant" in replies[1]["question"] and "documents" not in replies[1]["question"]
    assert "50 euros" in replies[1]["text"]
    assert replies[2]["country"] == "DE" and "visa étudiant" in replies[2]["question"]
    assert all(e["country"] == "DE" for e in replies[2]["response"]["evidence"])


def test_explain_again_keeps_the_question_and_changes_only_the_writing(monkeypatch):
    calls = []
    real = routes.research_once

    def spy(index, question, *args, simple=False, **kwargs):
        calls.append((question, simple))
        return real(index, question, *args, simple=simple, **kwargs)

    monkeypatch.setattr(routes, "research_once", spy)
    question = "Quels documents faut-il pour un visa étudiant ?"
    talk(question, "je n'ai pas compris, explique plus simplement", country="FR")
    assert calls == [(question, False), (question, True)]


def test_a_complete_question_is_not_mixed_with_the_previous_one():
    _, second = talk("Quels documents faut-il pour un visa étudiant ?", "Quel est le salaire minimum pour la Carte bleue en Allemagne ?", country="FR")
    assert second["question"] == "Quel est le salaire minimum pour la Carte bleue en Allemagne ?" and second["country"] == "DE"


def test_two_countries_are_never_mixed():
    first, second = talk("visa étudiant en France ou en Espagne ?", "Espagne")
    assert first["kind"] == "ask_country" and set(first["choices"]) == {"FR", "ES"}
    assert second["country"] == "ES"


def test_uncovered_country_and_prediction_are_refused():
    japan, prediction = talk("et un visa pour le Japon ?", "est-ce que ma demande sera acceptée ?", country="FR")
    assert japan["kind"] == "abstention" and japan["choices"] and japan["response"] is None
    assert prediction["kind"] == "abstention" and "prédire" in prediction["text"]


def test_a_visit_to_france_uses_schengen_pages_and_says_so():
    [reply] = talk("visa touristique, combien ça coûte ?", country="FR")
    assert reply["kind"] == "answer" and reply["country"] == "SCHENGEN" and "Schengen" in reply["text"].splitlines()[0]


@pytest.mark.parametrize("country, question", [(c, q) for c, qs in _all_suggestions().items() for q in qs])
def test_every_suggestion_has_a_sourced_answer(country, question):
    [reply] = talk(question, country=country)
    assert reply["kind"] == "answer" and reply["country"] == country and reply["response"]["evidence"]
    assert question not in reply["suggestions"]


def test_small_talk_uses_the_llm_and_is_labelled(monkeypatch):
    llm = use(monkeypatch, TalkingLLM())
    [reply] = talk("je suis triste et perdu")
    assert reply["kind"] == "chat" and reply["by_ai"] and reply["text"] == llm.data["reply"] and reply["response"] is None


def test_without_llm_small_talk_still_gets_a_helpful_reply():
    [reply] = talk("raconte-moi une blague")
    assert reply["kind"] == "chat" and not reply["by_ai"] and reply["choices"]


@pytest.mark.parametrize("llm", [
    TalkingLLM("Le visa pour la France est gratuit."), TalkingLLM("Bonne idée !", needs_source=True)])
def test_an_unsourced_rule_never_reaches_the_user(monkeypatch, llm):
    use(monkeypatch, llm)
    [reply] = talk("Où trouver un logement étudiant pas cher à Lyon ?", country="FR")
    assert llm.prompts and reply["kind"] == "abstention" and not reply["by_ai"] and llm.data["reply"] not in reply["text"]


@pytest.mark.parametrize("text", [
    "Le visa coûte 90 euros.", "Il faut attendre deux mois.", "Votre demande sera acceptée, courage !", "Voir https://exemple.ma",
    "Vous devez passer par le consulat.", "Les Marocains entrent librement au Canada.", "Le visa n'est pas nécessaire ?",
    "Je peux vous aider : le visa est gratuit.", "", "L'Allemagne recrute beaucoup d'ingénieurs.",
])
def test_the_filter_refuses_facts(text):
    assert not is_safe_chat(text)


@pytest.mark.parametrize("text", [
    "C'est normal d'être stressé. Prenez les étapes une par une.", "Souhaitez-vous parler de votre visa ?",
    "Dans votre lettre, expliquez votre parcours puis votre motivation.",
])
def test_the_filter_lets_conversation_through(text):
    assert is_safe_chat(text)


def test_bad_input_is_rejected():
    assert client.post("/chat", json={"message": ""}).status_code == 422
    assert client.post("/chat", json={"message": "a" * 1001}).status_code == 422
    assert client.post("/chat", json={"message": "salut", "country": "ZZ"}).json()["country"] is None
