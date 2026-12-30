# 08 — Le LLM dans le projet

Un **LLM** est un modèle qui comprend et écrit du texte. Dans ce projet, il aide **un seul agent, le Chercheur** (le RAG). Il est facultatif : sans lui, l'application marche comme avant.

## Pourquoi en ajouter un
Le corpus officiel est en anglais. Sans LLM, un lexique retrouve la bonne page à partir d'une question en français (`docs/05`), mais la réponse reste un passage en anglais. Le LLM comprend mieux les formulations libres et rédige la réponse en français.

```
question en français
   ─► LLM : traduit la question en anglais, avec 1 à 3 synonymes
   ─► code : cherche dans les pages officielles du pays (rien trouvé = abstention, le LLM n'écrit pas)
   ─► LLM : rédige 1 à 4 phrases en français, chacune avec la citation exacte qui la prouve
   ─► code (Contrôleur) : vérifie chaque phrase
   ─► LLM : relit chaque phrase face à sa citation, sans voir la question (il peut en retirer, jamais en ajouter)
   ─► réponse avec les phrases acceptées, ou extrait officiel si la première phrase est refusée
```

## Les 7 agents
| Agent | Code | LLM ? | Pourquoi |
|---|---|---|---|
| Chercheur | `knowledge/researcher.py` | **Oui** | Comprendre la question, rédiger en français |
| Contrôleur | `knowledge/controller.py` | Non | Il vérifie le LLM : il ne doit pas pouvoir se tromper comme lui |
| Lecteur de documents | `dossier/documents.py` | Non | Lecture de modèles connus et OCR |
| Vérificateur de critères | `dossier/rules.py` | Non, jamais | Un calcul doit être exact et explicable |
| Chef d'orchestre | `orchestrator.py` | Non | Le chemin est fixe, un humain valide |
| Identité | `accounts/identity.py` | Non | Comparaison de visages et lecture de la CIN |
| Orientation | `accounts/orientation.py` | Non | Questions fixes et mots-clés |

`docs/01` décrit les cinq premiers. Identité et Orientation ont été ajoutés ensuite.

## Ce que le Contrôleur refuse
Le LLM peut se tromper. Une phrase est retirée si elle :
- cite un passage qui n'existe pas mot pour mot dans la source ;
- contient un chiffre absent de sa citation, en chiffres ou en lettres (de deux à douze, et les dizaines courantes) ;
- change l'unité (jours en mois, dollars en euros) ;
- change le sens d'une limite (« au plus » en « au moins » ou « au plus tard ») ;
- ajoute ou perd une négation.

L'écran prévient quand une phrase a été retirée, et indique toujours qu'un texte vient d'une IA. Si la première phrase, celle qui répond, est refusée, on montre le passage officiel sans phrase du LLM.

**Ce qui peut encore passer :** une phrase au mauvais sens qui garde les bons chiffres, si la relecture du LLM ne la voit pas, ou une condition oubliée. C'est pourquoi le passage officiel reste affiché dessous.

## La conversation
Dans la discussion, le LLM peut aussi répondre à un message général (stress, conseils pour écrire une lettre). Ce texte n'a **pas de source**, et l'écran le dit. Le code le refuse s'il contient un chiffre, un lien, une promesse de résultat, ou une affirmation sur un visa, un pays ou une démarche : l'assistant répond alors qu'il n'a pas trouvé de page officielle. Ce filtre repère des mots, il n'est donc pas parfait.

Politesse, aide et choix du pays sont gérés par du code : réponse immédiate, même sans LLM. Pour un message général, le LLM reçoit aussi les quatre derniers échanges de la discussion, jamais le profil ni les documents.

## Installer (Windows, PowerShell)
1. Installer Ollama : <https://ollama.com/download>. C'est gratuit et sans compte.
2. Télécharger le modèle (3,3 Go, une seule fois) :
   ```powershell
   ollama pull qwen3.5:4b-q4_K_M
   ```
3. Lancer l'application avec le LLM :
   ```powershell
   cd C:\Users\PC\smart-immigration\src
   $env:LLM_PROVIDER = "ollama"
   python -m uvicorn smart_immigration.api:app --reload
   ```
4. Vérifier : l'écran « Questions sur les démarches » affiche « IA activée ». Sinon il dit pourquoi : IA désactivée (`LLM_PROVIDER` absent dans ce terminal), Ollama arrêté, ou modèle non téléchargé. Même information dans <http://127.0.0.1:8000/health>, champ `llm_status`. Après une mise à jour du code, refaire `npm run build` dans `frontend-app`.

La première question est plus lente, car le modèle se charge en mémoire. **Poser une question avant de commencer la démo.** Si Ollama est arrêté, l'application répond sans LLM.

Une question déjà posée est **répondue tout de suite** : la réponse est gardée en mémoire jusqu'à l'arrêt du serveur, et relue par le Contrôleur à chaque fois. Avant la démo, posez donc une fois, mot pour mot, les questions prévues, avec le même pays et le même motif.

Autres réglages : `LLM_MODEL`, `OLLAMA_URL`, `LLM_TIMEOUT` (90 secondes par appel par défaut).

## Pourquoi ce modèle
Essai du 23 décembre 2026, 7 questions, même code :

| Modèle | Réponses rédigées et acceptées | Remarque |
|---|---|---|
| **`qwen3.5:4b-q4_K_M`** | 5 réponses rédigées sur 7 | Français le plus complet : choisi |
| `qwen3:4b-instruct` | 5 sur 7 | Réponses plus courtes, une question traduite de travers dans un autre essai |
| `qwen3-vl:2b-instruct` (déjà sur le PC d'Ilyass) | 2 sur 7 | Trop petit : le Contrôleur refuse presque tout |
| `qwen3:4b` | aucune | Version « thinking » : elle dépasse la limite sans répondre |

`gemma4:31b-cloud` et `qwen3.5:cloud`, aussi présents sur le PC, ne sont **pas locaux** : la question part sur les serveurs d'Ollama et il faut Internet.

## Données
Le LLM ne reçoit que la question, des passages officiels et, pour un message général, les derniers échanges de la discussion. Jamais le profil, la CIN ni les documents. Avec un modèle local, rien ne quitte l'ordinateur (à ne pas confondre avec les modèles `cloud`). Un candidat peut quand même écrire une information personnelle dans sa question.

## Mesurer
```powershell
cd C:\Users\PC\smart-immigration\src
$env:LLM_PROVIDER = "ollama"
python -m smart_immigration.knowledge.evaluate --fr
```

*Mesure faite avant l'ajout du lexique français (29 décembre) : la colonne « Sans LLM » a changé, voir `docs/05`. La colonne « Avec LLM » est à refaire sur le PC de la démo.*

Résultat du 23 décembre 2026, corpus d'amorçage, recherche par mots-clés, `qwen3.5:4b-q4_K_M`, 14 questions écrites après les réglages (`held_out`) :

| | Sans LLM | Avec LLM |
|---|---|---|
| Bonne source montrée | 0 sur 10 | **10 sur 10** |
| Abstention correcte (sujet absent du corpus) | 4 sur 4 | 4 sur 4 |
| Réponse rédigée en français | 0 | 5 sur 10 |
| Extrait officiel en anglais à la place | 0 | 5 sur 10 |

À dire honnêtement au jury :
- 14 questions, c'est peu. Elles ont été écrites par Claude, qui connaissait les titres du corpus : la mesure est **optimiste**. Ajoutez des questions à vous, sans regarder le corpus.
- Un premier passage sur ces questions a servi à corriger deux défauts du contrôle, puis la mesure a été refaite.
- « Bonne source » ne veut pas dire « réponse parfaite » : relire les réponses à la main reste nécessaire.
- Le contrôle est strict : la moitié des textes du LLM est remplacée par l'extrait officiel. C'est voulu, une réponse en anglais vaut mieux qu'une réponse fausse.
- Temps médian : 75 secondes par question sur un serveur **sans carte graphique**. À mesurer sur le PC de la démo.
