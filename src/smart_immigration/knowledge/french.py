"""Comprendre une question en francais sans LLM, avec un lexique (data/lexique_fr_en.yaml).

Une question devient une liste d'« idees ». Chaque idee est une liste de facons de la dire en anglais :
    « frais de visa » -> [[fee], [cost], ...], [[visa]]
Une idee est trouvee dans un passage si UNE de ses traductions y est en entier. Un mot inconnu du lexique reste une idee
a lui seul : il compte contre la reponse, donc une question sujet finit en abstention.
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import yaml

from .retrieval import content_tokens, tokenize

LEXICON_PATH = Path(__file__).resolve().parents[3] / "data" / "lexique_fr_en.yaml"

# Mots francais sans sujet propre. « combien », « duree »... sont dans le lexique, pas ici.
_STOP = frozenset(
    "a assez afin ai aie ainsi alors apres as au aucun aucune aura aussi autre aux avant avec avez avoir avons ayant beaucoup besoin "
    "bien c ca car ce cela celui ces cet cette chaque chez ci comme comment concernant d dans de depuis des dire dois doit "
    "doivent donc donner dont du elle en encore ensuite entre es est et etait etant etat ete etes etre eu eux existe expliquer "
    "faire fais fait falloir faudra faut font il ils indiquer j je jusqu l la le les leur leurs liste lister lorsque lui m ma "
    "mais me meme merci mes moi moins mon n ne ni nos notre nous obtenir on ont ou oui par parce partie pas pendant peut "
    "peuvent peux plus plusieurs possible pour pourquoi pouvez pouvoir pourra pourrais prendre puis puisse qu quand que quel "
    "quelle quelles quelqu quels qui quoi s sa sans savoir se sera serai ses si soit son sont sous suis suivre sur t ta "
    "te tes toi ton toujours tous tout toute toutes tres trop trouver tu un une uns va vais veut veux voici voila voudrais "
    "vont vos votre voulez vouloir vous y avoir bonjour svp plait souhaite souhaiterais peuton puisje aller partir seul seule "
    "fonctionne fonctionner marche hors pres".split())
# Mots grammaticaux qui disent dans quelle langue la question est ecrite.
_FRENCH = frozenset("le les des du un une est pour dans avec je mon ma mes quel quelle quels quelles combien comment faut "
                    "dois doit au aux et ou sur puis peut qui quoi pourquoi quand sont ai vous votre".split())
_ENGLISH = frozenset("the what how is are do does for of to my can which who when where with and need".split())


def _plain(token: str) -> str:
    """Singulier approche : « etudes » et « etude » se retrouvent."""
    if token == "mois":  # sinon « raconte-moi » parlerait de mois
        return token
    return token[:-1] if len(token) > 3 and token[-1] in "sx" else token


@lru_cache(maxsize=1)
def _lexicon() -> list[tuple[tuple[str, ...], list[frozenset[str]]]]:
    raw = yaml.safe_load(LEXICON_PATH.read_text(encoding="utf-8"))
    entries = []
    for key, words in raw.items():
        pattern = tuple(p if p.endswith("*") else _plain(p) for p in str(key).split())
        entries.append((pattern, [frozenset(content_tokens(word)) for word in words]))
    return sorted(entries, key=lambda e: (-len(e[0]), -sum(map(len, e[0]))))


def _matches(pattern: tuple[str, ...], tokens: list[str]) -> bool:
    return len(tokens) >= len(pattern) and all(
        t.startswith(p[:-1]) if p.endswith("*") else _plain(t) == p for p, t in zip(pattern, tokens))


def _entry(tokens: list[str]) -> tuple[int, list[frozenset[str]]] | None:
    return next(((len(pattern), words) for pattern, words in _lexicon() if _matches(pattern, tokens)), None)


def is_french(question: str) -> bool:
    tokens = tokenize(question)
    if _ENGLISH & set(tokens):
        return False
    if _FRENCH & set(tokens) or any(unicodedata.combining(c) for c in unicodedata.normalize("NFD", question)):
        return True
    # Mots-cles sans phrase (« frais visa etudiant ») : un mot du lexique qui n'existe pas en anglais.
    return any(found and not any(frozenset(content_tokens(token)) <= words for words in found[1])
               for token in tokens if (found := _entry([token])))


def known(text: str) -> list[str]:
    """Mots du texte qui ouvrent une expression du lexique de l'immigration."""
    tokens = tokenize(text)
    return [token for i, token in enumerate(tokens) if _entry(tokens[i:])]


def knows(text: str) -> bool:
    return bool(known(text))


def concepts(question: str, country_words: dict[str, set[str]], country: str | None = None) -> list[list[frozenset[str]]]:
    """Idees de la question. Le pays deja choisi dans l'ecran n'en est pas une : ses passages ne le repetent pas."""
    here = country.strip().upper() if country else None
    tokens, found, i = tokenize(question), [], 0
    while i < len(tokens):
        if entry := _entry(tokens[i:]):
            size, words = entry
            code = None
        else:
            size, words = 1, [frozenset({tokens[i]})]
            code = next((c for c, names in country_words.items() if tokens[i] in names), None)
            if code:
                words = [frozenset({name}) for name in sorted(country_words[code])]
        skip = (code is not None and code == here) or (entry is None and (tokens[i] in _STOP or len(tokens[i]) < 2))
        if not skip and words not in found:
            found.append(words)
        i += size
    return found


def terms(ideas: list[list[frozenset[str]]]) -> set[str]:
    return {token for idea in ideas for words in idea for token in words}


def coverage(ideas: list[list[frozenset[str]]], tokens: set[str]) -> float:
    """Part des idees de la question presentes dans ces mots."""
    return sum(any(words <= tokens for words in idea) for idea in ideas) / len(ideas) if ideas else 0.0


# « Est-ce que ma demande sera acceptee ? » : aucune page officielle ne repond a cela, et le projet s'interdit de le predire.
_PREDICTION = re.compile(
    r"\b(?:sera|seront|serai|va|vais|vont|serait)\b.{0,30}\b(?:accepte|refuse|approuve|rejete|obtenir|avoir)"
    r"|\bchances?\b|\bwill\b.{0,60}\b(?:accepted|approved|refused|rejected|granted)\b", re.IGNORECASE)


def asks_for_a_prediction(question: str) -> bool:
    return bool(_PREDICTION.search(" ".join(tokenize(question))))
