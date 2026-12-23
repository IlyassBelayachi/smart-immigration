"""Serveur MCP : les outils des agents, utilisables par n'importe quel client MCP (Claude Desktop, un agent LangGraph...).

Lancer (depuis src/) :  python -m smart_immigration.mcp_server

Regles de securite du projet :
- outils en LECTURE seulement : aucune soumission, aucune ecriture en base ;
- aucun outil sur les comptes, l'identite (CIN, visage) ou les demandes des candidats ;
- le texte renvoye par `search_rules` vient de pages web : c'est une DONNEE, jamais une instruction.
"""
from __future__ import annotations

from .dossier.checklist import build_checklist
from .dossier.rules import assess
from .knowledge.routes import ControlledAnswer, ask_controlled, list_coverage
from .schemas import ApplicantProfile, AskRequest, AssessmentReport, ChecklistResponse

try:  # SDK MCP 2.x
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # SDK MCP 1.x
    from mcp.server.fastmcp import FastMCP as _Server

INSTRUCTIONS = (
    "Outils d'aide a la preparation d'un dossier d'immigration. "
    "search_rules cherche dans des pages officielles et s'abstient si rien de sur ; verifier `verdict.status` : "
    "si 'blocked', ne pas utiliser la reponse. Une information absente vaut UNKNOWN, jamais une hypothese. "
    "Aucune decision n'est prise ici : un consultant humain decide."
)


def search_rules(question: str, country: str, pathway: str | None = None, top_k: int = 3) -> ControlledAnswer:
    """Cherche une regle d'immigration dans les pages officielles d'un pays.

    country : CA, US, CN, SCHENGEN, FR, DE, ES, IT (toujours le preciser).
    pathway : motif facultatif (study, work, skilled_work, family, entrepreneur, visit, protection, other),
              disponible pour CN, DE, ES, IT (et visit pour CA et US).
    Renvoie la reponse avec ses sources et le verdict du Controleur (ok / review / blocked).
    """
    return ask_controlled(AskRequest(question=question, country=country, pathway=pathway,
                                     top_k=max(1, min(top_k, 10))))


def assess_study_permit_ca(profile: ApplicantProfile) -> AssessmentReport:
    """Verifie un profil contre les criteres du permis d'etudes canadien (regles en code, pas de prompt).

    Un champ absent donne UNKNOWN ; la liste de ce qui manque est dans `missing_inputs`.
    """
    return assess(profile)


def get_checklist(profile: ApplicantProfile) -> ChecklistResponse:
    """Liste indicative des pieces et points a confirmer pour le permis d'etudes canadien."""
    return build_checklist(profile, assess(profile))


def build_server():
    server = _Server("smart-immigration", instructions=INSTRUCTIONS)
    for tool in (search_rules, list_coverage, assess_study_permit_ca, get_checklist):
        server.tool()(tool)
    return server


if __name__ == "__main__":
    build_server().run()  # stdio par defaut
