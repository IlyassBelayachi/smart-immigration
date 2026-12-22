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
| `POST /orchestrate` `{question?, country?, pathway?, dossier?}` (candidat connecté) | Lance la tâche. Réponse : `draft_ready`, `completed_without_answer` ou `waiting_for_human` (avec la raison de la pause) |
| `GET /orchestrate` (connecté) | Le candidat voit ses tâches ; le consultant voit celles de tous, avec la réponse proposée à relire |
| `POST /orchestrate/{task_id}/resume` `{approved, note}` (consultant connecté) | L'humain décide ; le graphe reprend et produit le rapport. Le message est obligatoire et lu par le candidat |

Dans l'interface : le candidat pose une question ; si la réponse n'est pas sûre, le bouton **Demander à un consultant** l'envoie. Le consultant la traite dans **Questions à valider**, puis le candidat lit sa réponse sous **Mes questions envoyées**.

Statuts finaux : `draft_ready`, `completed_without_answer`, `rejected_by_human`.

## Limites à annoncer
- Les tâches sont enregistrées dans la base (table `orchestration_tasks`), questions des candidats comprises : prévoir une durée de conservation pour un vrai usage. Un redémarrage du serveur pendant la pause ne perd rien.
- Tous les consultants voient toutes les questions (pas encore d'attribution).
- Le Vérificateur ne couvre que le permis d'études canadien (les règles de Hicham).
- L'envoi d'un dossier passe par l'API seulement ; l'interface n'envoie que des questions. Le Lecteur de documents n'est pas encore branché.
