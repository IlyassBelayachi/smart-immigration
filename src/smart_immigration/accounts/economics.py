"""Comparaisons de PIB par habitant à partir du millésime local Banque mondiale."""
import json
import re
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parents[3] / "data" / "gdp_per_capita.json"
GDP = re.compile(r"\bpib(?: nominal)?(?:\s*\/\s*|\s+(?:par|per)\s+)(?:habitant|capita)\b")
GDP_TYPO = re.compile(r"\bpays par habitant\b")
REFERENCE_COUNTRIES = {
    "maroc": "MA", "canada": "CA", "france": "FR", "espagne": "ES", "algerie": "DZ",
    "tunisie": "TN", "etats-unis": "US", "allemagne": "DE", "royaume-uni": "GB",
}
FACTORS = {"deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10}
FACTOR = re.compile(r"\b(\d{1,6}(?:[.,]\d{1,2})?|deux|trois|quatre|cinq|six|sept|huit|neuf|dix)\s*(?:fois\b|x\b)")
REFERENCE = re.compile(
    r"\b(?:celui d[eu]|celui des|par rapport a|compare a|fois (?:le |la )?pib d[eu])\s+"
    r"(?:(?:le|la|les)\s+)?([a-z-]+)"
)


@lru_cache(maxsize=1)
def dataset() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def comparison_criteria(messages: list[str]) -> tuple[str | None, float | None]:
    reference, factor = None, None
    for message in messages:
        if match := REFERENCE.search(message):
            reference = REFERENCE_COUNTRIES.get(match.group(1))
        elif message.strip(" .?!") in REFERENCE_COUNTRIES:
            reference = REFERENCE_COUNTRIES[message.strip(" .?!")]
        if match := FACTOR.search(message):
            raw = match.group(1)
            factor = FACTORS[raw] if raw in FACTORS else float(raw.replace(",", "."))
    return reference, factor


def compare_gdp(reference: str, factor: float) -> dict:
    data = dataset()
    values = data["values"]
    base = values[reference]
    minimum = base * factor
    matches = [
        {"code": code, "value": value, "ratio": round(value / base, 2)}
        for code, value in sorted(values.items(), key=lambda item: (-item[1], item[0]))
        if code != reference and value >= minimum
    ]
    return {"reference": reference, "reference_value": base, "factor": factor,
            "minimum": minimum, "year": data["year"], "source": data["source"], "matches": matches}
