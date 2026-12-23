# Couverture : quels pays, quels motifs

La plateforme vise les Marocains qui veulent partir **légalement**, pour tous les motifs, vers les pays les plus demandés. Ce tableau dit où nous en sommes. Il est calculé à partir du code : un test échoue s'il n'est plus à jour.

<!-- tableau:debut -->
| Pays | Études | Visite | Travail | Travail qualifié | Famille | Entrepreneur | Protection |
|---|---|---|---|---|---|---|---|
| Canada | **Règles** | **Règles** | – | – | – | – | – |
| États-Unis | **Règles** | **Règles** | – | – | – | – | – |
| Chine | **Règles** | **Règles** | **Règles** | – | **Règles** | – | – |
| France | **Règles** | **Règles** | – | – | – | – | – |
| Allemagne | **Règles** | **Règles** | Réponses | **Règles** | Réponses | Réponses | Réponses |
| Espagne | **Règles** | **Règles** | Réponses | Réponses | Réponses | Réponses | – |
| Italie | **Règles** | **Règles** | Réponses | Réponses | Réponses | Réponses | Réponses |
| Autres pays Schengen | – | **Règles** | – | – | – | – | – |
<!-- tableau:fin -->

- **Règles** : le formulaire pose les questions du parcours et le code donne un verdict par critère, avec la page officielle.
- Réponses : l'écran « Questions sur les règles » sait répondre avec une source, mais aucun critère n'est vérifié automatiquement.
- – : rien n'est vérifié. Le candidat peut quand même envoyer sa demande, le consultant examine tout à la main.

Une case « Règles » ne couvre pas tous les visas du motif. Exemple : pour l'Allemagne, « Travail qualifié » couvre la Carte bleue européenne seulement.

## Comment ajouter un parcours

1. Ouvrir la page officielle du pays. Ne rien écrire de mémoire.
2. Ajouter le parcours dans `data/pathways/<pays>.yaml` : une règle par critère, avec sa source et la date de lecture (`reviewed`).
3. Ajouter les questions manquantes dans `data/pathways/questions.yaml`.
4. Lancer `python -m smart_immigration.knowledge.coverage` depuis `src/`, puis `pytest -q tests/knowledge/test_pathways.py`.

Le permis d'études canadien reste dans `rules/study_permit_ca.yaml` (Hicham).

## Quand le code refuse de conclure

- Réponse absente : « Information manquante », jamais une supposition.
- Montant périmé : les montants allemands de 2026 ne sont plus utilisés à partir du 1er janvier 2027. Il faut relire la page et mettre à jour `minimum`, `valid_until` et `reviewed`.
- Règle lue il y a plus de 180 jours : elle n'est plus appliquée.
- Montant introuvable : pour l'Espagne, le document du consulat donne l'IPREM de 2024. Le montant actuel n'est donc pas codé.
- Autre nationalité que marocaine : les règles ne sont pas appliquées, car elles ont été vérifiées pour des Marocains.

## Ordre proposé pour la suite

1. Avant la soutenance : relire les montants allemands en janvier, puis faire relire chaque parcours par un des deux étudiants.
2. Ensuite, compléter les parcours où le corpus a déjà des réponses : Allemagne, Espagne et Italie (travail, famille).
3. Puis les parcours sans rien : travail et famille pour la France, le Canada et les États-Unis.
4. Plus tard : entrepreneur, protection, Belgique, Pays-Bas, Suisse et autres pays.

La protection (asile) ne doit pas recevoir de verdict automatique : c'est une situation sensible, à confier à un humain.
