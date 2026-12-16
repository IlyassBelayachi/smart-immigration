# 06 — Chef d'orchestre

Le chef d'orchestre (`src/smart_immigration/orchestrator.py`, LangGraph) enchaîne les assistants et **s'arrête pour demander à un humain** quand quelque chose est incertain.

```
question ─► Chercheur ─► Contrôleur ─┐
dossier  ─► Vérificateur de critères ─┴─► PAUSE : validation humaine ─► rapport brouillon
```

## Règles
- Chaque étape est du code fixe : aucun modèle de langage ne décide du chemin.
- Chaque assistant rend un `AgentResult` (le contrat commun de `schemas.py`).
- **Pause obligatoire** si un assistant s'abstient, doute ou bloque, et **toujours** quand un dossier est présent.
- Une réponse bloquée par le Contrôleur n'est jamais montrée, même si l'humain approuve : le rapport finit en `completed_without_answer`.
- Le rapport est un **brouillon**. Rien n'est soumis ; la décision revient à un consultant.

## Utilisation
| Appel | Rôle |
|---|---|
| `POST /orchestrate` `{question?, country?, pathway?, dossier?}` | Lance la tâche. Réponse : `draft_ready`, `completed_without_answer` ou `waiting_for_human` (avec ce qu'il faut valider) |
| `POST /orchestrate/{task_id}/resume` `{approved, note?}` | L'humain décide ; le graphe reprend et produit le rapport |

Statuts finaux : `draft_ready`, `completed_without_answer`, `rejected_by_human`.

## Limites à annoncer
- Les tâches sont gardées **en mémoire** : elles disparaissent au redémarrage du serveur (suffisant pour la démo, pas pour un vrai usage).
- Les routes ne demandent pas encore de connexion : l'identifiant de tâche (aléatoire) est la seule protection. À brancher sur les comptes avant tout usage réel.
- Le Vérificateur ne couvre que le permis d'études canadien (les règles de Hicham).
- Pas encore branché à l'interface.
