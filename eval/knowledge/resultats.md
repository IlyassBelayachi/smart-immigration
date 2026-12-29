# Résultats mesurés (partie Connaissance)

Fichier produit par `python -m smart_immigration.knowledge.measure` (depuis `src/`), sans LLM. Ne pas le modifier à la main.
Corpus : 113 passages, 43 pages officielles.

## Recherche et abstention

| Questions | Bonne page en premier (P@1) | Bonne page dans les 3 (hit@3) | MRR | Abstention correcte | Temps médian |
|---|---|---|---|---|---|
| Anglais | 36/40 (90 %) | 39/40 (98 %) | 0.93 | 10/10 (100 %) | 0 ms |
| Français, série 1 | 25/28 (89 %) | 27/28 (96 %) | 0.93 | 10/10 (100 %) | 2 ms |
| Français, série 2 | 16/18 (89 %) | 18/18 (100 %) | 0.93 | 8/8 (100 %) | 2 ms |

La série 1 a servi à écrire le lexique et la série 2 à le corriger : ces chiffres sont optimistes. Premier essai sur la série 2, avant correction : 15/18 bonnes pages et 7/8 abstentions.

## Choix du seuil (questions en français)

Le seuil est la part des idées de la question à retrouver dans un passage pour oser répondre.

| Seuil | Bonne page dans les 3 | Abstention correcte |
|---|---|---|
| 0.4 | 45/46 (98 %) | 16/18 (89 %) |
| 0.5 | 45/46 (98 %) | 16/18 (89 %) |
| 0.6 (choisi) | 45/46 (98 %) | 18/18 (100 %) |
| 0.7 | 42/46 (91 %) | 18/18 (100 %) |
| 0.8 | 37/46 (80 %) | 18/18 (100 %) |

## Contrôleur : erreurs introduites exprès

Chaque phrase du corpus est abîmée par un programme, puis donnée au Contrôleur comme si un LLM l'avait écrite. Ce sont des erreurs simples et en anglais : une vraie erreur de sens peut passer.

| Erreur introduite | Phrases refusées |
|---|---|
| Citation inventée | 423/423 (100 %) |
| Négation retirée | 93/99 (94 %) |
| Montant ou durée modifié | 165/166 (99 %) |
| Unité de durée changée | 40/42 (95 %) |
| Devise changée | 15/15 (100 %) |
| Aucune (phrase correcte refusée à tort) | 0/423 (0 %) |
