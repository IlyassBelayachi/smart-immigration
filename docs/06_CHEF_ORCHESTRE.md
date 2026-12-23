# 06 — Chef d'orchestre

Le chef d'orchestre (`src/smart_immigration/orchestrator.py`, LangGraph) enchaîne les assistants et **s'arrête pour demander à un humain** quand quelque chose est incertain.

```
question ─► Chercheur ─► Contrôleur ─────────────┐
pièce PDF ─► Lecteur ─► Vérificateur de critères ─┴─► PAUSE : validation humaine ─► recalcul ─► rapport brouillon
```

## Règles
- Le chemin est du code fixe : le LLM (facultatif, voir `docs/08_LLM.md`) aide le Chercheur à traduire et à rédiger, il ne décide jamais de l'étape suivante.
- Chaque assistant rend un `AgentResult` (le contrat commun de `schemas.py`).
- **Pause obligatoire** si un assistant s'abstient, doute ou bloque, et **toujours** quand un dossier est présent.
- Une réponse bloquée par le Contrôleur n'est jamais montrée, même si l'humain approuve : le rapport finit en `completed_without_answer`.
- Le rapport est un **brouillon**. Rien n'est soumis ; la décision revient à un consultant.

## Utilisation
| Appel | Rôle |
|---|---|
| `POST /orchestrate` `{question?, country?, pathway?, dossier?}` (candidat connecté) | Lance la tâche. Réponse : `draft_ready`, `completed_without_answer` ou `waiting_for_human` (avec la raison de la pause) |
| `GET /orchestrate` (connecté) | Le candidat voit ses tâches ; le consultant voit celles de tous, avec la réponse proposée à relire |
| `POST /orchestrate/requests/{id}` (consultant connecté) | Lance le Lecteur sur le PDF original d'une demande Canada–Études, puis le Vérificateur |
| `POST /orchestrate/{task_id}/resume` `{approved, note, fields?}` (consultant connecté) | L'humain décide ; le graphe reprend et produit le rapport. Le message est obligatoire et lu par le candidat |

Dans l'interface : le candidat pose une question ; si la réponse n'est pas sûre, le bouton **Demander à un consultant** l'envoie. Le consultant la traite dans **Questions à valider**, puis le candidat lit sa réponse sous **Mes questions envoyées**.

Pour un dossier : le consultant ouvre une demande Canada–Études et clique sur **Lancer les agents sur ce dossier**. Le Lecteur relit lui-même le PDF original, sans se fier aux champs modifiés par le candidat ; l'écran signale les différences. Une valeur lue ne compte dans les critères qu'après confirmation par le consultant. Approuver ou refuser la demande reste une action séparée.

Statuts finaux : `draft_ready`, `completed_without_answer`, `rejected_by_human`.

## Limites à annoncer
- Les tâches sont enregistrées dans la base (table `orchestration_tasks`), questions des candidats comprises : prévoir une durée de conservation pour un vrai usage. Un redémarrage du serveur pendant la pause ne perd rien.
- Tous les consultants voient toutes les questions (pas encore d'attribution).
- Le Vérificateur ne couvre que le permis d'études canadien (les règles de Hicham).
- Une demande ne contient qu'un seul PDF, donc le Lecteur ne compare pas encore plusieurs pièces entre elles. Il ne lit que les trois modèles de spécimens.
