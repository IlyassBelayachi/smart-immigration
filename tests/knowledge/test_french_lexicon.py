"""Questions en francais sans LLM : le lexique trouve la bonne page, ou l'application s'abstient."""
import pytest

from smart_immigration.knowledge import french
from smart_immigration.knowledge.evaluate import QUESTIONS, load_questions
from smart_immigration.knowledge.qa import COUNTRY_WORDS, answer
from smart_immigration.knowledge.researcher import MEMORY_SIZE, _memory, research_once
from smart_immigration.knowledge.retrieval import LexicalIndex, content_tokens, load_chunks

from test_researcher_llm import EN, FR, FakeLLM


@pytest.fixture(scope="module")
def index():
    return LexicalIndex(load_chunks())


@pytest.fixture(autouse=True)
def empty_memory():
    _memory.clear()
    yield
    _memory.clear()


@pytest.mark.parametrize("question, french_expected", [
    ("Combien coûtent les frais SEVIS ?", True), ("frais visa etudiant", True), ("liste moi les documents", True),
    ("How much is the SEVIS fee?", False), ("SEVIS fee student", False), ("documents requested visa France", False),
])
def test_language_is_recognised(question, french_expected):
    assert french.is_french(question) is french_expected


def test_longest_expression_wins_and_selected_country_is_not_an_idea():
    ideas = french.concepts("Comment avoir une carte de séjour en France ?", COUNTRY_WORDS, "FR")
    assert len(ideas) == 1 and frozenset({"residence", "permit"}) in ideas[0]
    assert len(french.concepts("Comment avoir une carte de séjour en France ?", COUNTRY_WORDS)) == 2


def test_unknown_words_count_against_the_answer():
    ideas = french.concepts("Quel est le meilleur restaurant pour un étudiant ?", COUNTRY_WORDS)
    assert french.coverage(ideas, set(content_tokens("student visa"))) == pytest.approx(1 / 3)


@pytest.mark.parametrize("name, sources, abstentions", [("questions_fr.jsonl", 27, 10), ("questions_fr_2.jsonl", 18, 8)])
def test_measured_level_does_not_drop(index, name, sources, abstentions):
    good = [0, 0]
    for q in load_questions(QUESTIONS.with_name(name)):
        r = answer(index, q["q"], country=q["country"])
        good[q["expect"] is None] += q["expect"] in [e.source_id for e in r.evidence] if q["expect"] else not r.answered
    assert good[0] >= sources and good[1] >= abstentions


def test_extract_keeps_the_sentence_with_the_amount(index):
    r = answer(index, "Combien coûte le visa Schengen pour un adulte ?", country="SCHENGEN")
    assert "90 euros" in r.answer and r.answer in r.evidence[0].excerpt and r.retrieval["language"] == "fr"


@pytest.mark.parametrize("question", [
    "Est-ce que ma demande sera acceptée ?", "Quelles sont mes chances d'avoir le visa ?", "Will my visa be approved?"])
def test_no_prediction_even_with_the_llm(index, question):
    llm = FakeLLM()
    r = research_once(index, question, country="FR", llm=llm)
    assert not r.answered and "prédire" in r.abstention_reason and llm.calls == []


@pytest.mark.parametrize("question", ["Comment demander un visa pour le Japon ?", "How to get a visa for Australia?"])
def test_country_without_sources_is_refused(index, question):
    r = answer(index, question, country="US")
    assert not r.answered and "absent du corpus" in r.abstention_reason


def test_language_of_study_is_not_another_country(index):
    assert "question_country" not in answer(index, "Faut-il parler français pour étudier au Québec ?", country="CA").retrieval
    assert "question_country" not in answer(index, "Quel niveau de français pour un permis d'études ?", country="CA").retrieval
    assert answer(index, "Quel visa français pour étudier ?", country="DE").retrieval["question_country"] == "FR"


# ---------- Memoire des reponses du LLM ----------
def test_same_question_is_answered_from_memory(index):
    llm = FakeLLM()
    first = research_once(index, FR, country="US", llm=llm)
    calls = len(llm.calls)
    again = research_once(index, f"  {FR.upper()} ", country="US", llm=llm)
    assert calls and len(llm.calls) == calls and again.answer == first.answer
    again.evidence.clear()  # modifier une reponse ne doit pas abimer la memoire
    assert research_once(index, FR, country="US", llm=llm).evidence
    research_once(index, FR, llm=llm)  # sans le filtre pays, c'est une autre question
    assert len(llm.calls) > calls


def test_an_llm_failure_is_never_remembered(index):
    assert research_once(index, EN, country="US", llm=FakeLLM(fail_on="write")).retrieval["llm"]["status"] == "unavailable"
    assert research_once(index, EN, country="US", llm=FakeLLM()).retrieval["llm"]["status"] == "written"


def test_memory_is_bounded(index):
    for n in range(MEMORY_SIZE + 3):
        research_once(index, f"{EN} {n}", country="US", llm=FakeLLM(answered=False, statements=()))
    assert len(_memory) <= MEMORY_SIZE
