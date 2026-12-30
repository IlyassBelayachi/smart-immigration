# RAG multi-pays (chaîne CONNAISSANCE)

## Ce qui est couvert
| Pays | Parcours | Sources officielles lues le 2026-11-20 |
|---|---|---|
| CA Canada | permis d'études | IRCC (4 pages vérifiées + pages à relire) |
| US États-Unis | visa étudiant F/M | travel.state.gov (2 pages), ICE frais SEVIS |
| SCHENGEN | visa de court séjour (90 jours) | Commission européenne (2 pages) |
| FR France | visa long séjour étudiant | France-Visas, Campus France |

**Limite importante** : la page européenne ne couvre que le court séjour. Les visas pour étudier ou travailler dans l'espace Schengen sont **nationaux** : chaque pays a ses règles. La France sert d'exemple ; ajouter un pays = ajouter un fichier `data/sources_<pays>.yaml`.
Les pages `studyinthestates.dhs.gov` et `uscis.gov` n'ont pas pu être lues (refusées) : elles ne sont pas dans le corpus.

## Comment ça marche
1. `data/sources*.yaml` : une liste de pages officielles par pays. `python -m smart_immigration.knowledge.ingest` (depuis `src/`, avec Internet) les télécharge et crée `data/corpus/chunks.jsonl`. Sans cela, le corpus d'amorçage `data/seed/seed_chunks.jsonl` (reformulations courtes avec URL, date) est utilisé.
2. `/ask` (extrait officiel, sans LLM) accepte `country` et `pathway` (optionnels) pour ne chercher que dans un pays. **Sans filtre, un passage d'un autre pays peut arriver en premier** : l'interface doit toujours envoyer le pays de la demande.
3. Recherche **hybride** (`RAG_EMBEDDINGS=1` + `pip install fastembed`) : mots-clés (BM25) + sens (embeddings multilingues), fusionnés par rangs (RRF). Sans cela, BM25 seul.
4. Le système ne répond que si le passage contient assez de mots de la question (sinon il s'abstient). Les vecteurs servent à classer, pas à autoriser une réponse. Deux règles évitent les réponses d'un autre pays :
   - **Sigles et numéros** : si la question contient un sigle ou un numéro présent dans le corpus (SEVIS, VLS-TS, I-20), le passage doit le contenir. Des mots courants comme « fee » ne suffisent pas.
   - **Nom de pays** : si la recherche est limitée à un pays et que la question nomme un autre pays (« Schengen » avec le filtre US), le système s'abstient.
   Limite : une question écrite en minuscules sans nom de pays (« sevis fee » avec le filtre CA) n'est pas arrêtée par ces deux règles. Seuils toujours provisoires.

## Utiliser l’écran dans le portail React

- Une fois connecté, ouvrir l’onglet **Questions sur les règles** (candidat) ou **Questions sur les démarches** dans l’en-tête (consultant). C’est une discussion : on peut dire bonjour, demander ce que l’assistant sait faire, puis enchaîner (« et combien ça coûte ? », « et pour l’Allemagne ? », « explique plus simplement »). Le pays se choisit dans la liste ou s’écrit dans le message ; s’il manque, l’assistant le demande. Chaque réponse sur une règle affiche sa source.
- **Retour à mon espace** ramène à l’écran précédent et conserve la saisie en cours, y compris dans le formulaire candidat.
- Le portail appelle `/chat` (`knowledge/chat.py`), qui comprend la conversation puis utilise le même Chercheur et le même Contrôleur que `/ask/controlled`. Les questions proposées sont dans `data/suggestions_chat.yaml`. Le Contrôleur vérifie les sources et le contenu de la réponse. Il signale les réponses à relire et retire le texte et les sources des réponses bloquées. Une abstention du Chercheur reste visible avec sa raison.
- En développement, lancer l’API sur le port 8000 puis exécuter `npm ci` et `npm run dev` dans `frontend-app/`. Pour une API sur un autre port, définir `SMART_IMMIGRATION_API_URL` avant de lancer Vite. Avec `npm run build`, FastAPI sert le portail sur `/app/` après démarrage.

## Questions en français sans LLM
Le corpus est en anglais. `data/lexique_fr_en.yaml` relie les mots français de l'immigration à leurs équivalents anglais (« époux » : spouse, married). `knowledge/french.py` découpe la question en idées, et on répond seulement si au moins 60 % des idées sont dans un passage. Un mot inconnu compte contre la réponse. La réponse reste le passage enregistré, en anglais ; pour une réponse rédigée en français, il faut le LLM (`docs/08_LLM.md`).

Deux refus s'appliquent avec ou sans LLM : une question qui demande de **prédire une décision** (« ma demande sera-t-elle acceptée ? »), et une question sur un **pays absent du corpus** (Japon, Australie…).

Pour ajouter un mot : une ligne dans le lexique, puis `pytest -q tests/knowledge/test_french_lexicon.py`.

## Évaluer
`python -m smart_immigration.knowledge.measure` (depuis `src/`) produit les tableaux de `eval/knowledge/resultats.md` : bonne page trouvée, abstention, choix du seuil, erreurs arrêtées par le Contrôleur. Ils servent au chapitre « Résultats » du rapport.

**Chiffre à citer pour le français sans LLM : 15 bonnes pages sur 18 et 7 abstentions sur 8.** C'est le premier essai sur la série 2 (`questions_fr_2.jsonl`), avant correction. Les tableaux montrent le résultat après correction, donc plus flatteur. Les questions ont été écrites par Claude : ajoutez les vôtres.

`python -m smart_immigration.knowledge.evaluate` (depuis `src/`) ; avec `RAG_EMBEDDINGS=1` il compare BM25 et hybride. Les 24 questions de `data/eval/questions.jsonl` ont été écrites par l'assistant à partir du corpus : les résultats sont **optimistes**. À faire : ajouter des questions écrites par vous deux, sans regarder le corpus, avant de citer un chiffre devant le jury.

## Pas encore fait
Seuil anglais non calibré (le seuil français l'est, sur 64 questions) ; pas de règles de recommandation (checklist) pour US/Schengen/FR, seulement des réponses sourcées ; pages IRCC marquées `verified: false` à relire.

## Allemagne, Espagne, Italie (décembre 2026)

Choix : ce sont les pays de l'UE les plus demandés par les immigrants marocains (avec la France). Ils couvrent les 8 motifs de l'interface
(études, travail, travail qualifié, famille, entrepreneur, visite, protection, autre).

- Sources : uniquement des sites officiels (make-it-in-germany.com, auswaertiges-amt.de, bamf.de ; inclusion.gob.es, exteriores.gob.es ; esteri.it, lavoro.gov.it, prefettura.interno.gov.it, mimit.gov.it). Fichiers `data/sources_de.yaml`, `sources_es.yaml`, `sources_it.yaml`.
- Les passages sont rédigés à la main dans `data/seed/seed_chunks.jsonl` (pages en espagnol/italien, mise en page différente de canada.ca). Les fichiers sources portent `seed_only: true` : `ingest` ne les télécharge pas et ne les écrase donc pas.
- Montants vérifiés sur la page officielle le 2026-12-03 (ex. compte bloqué 11 904 €, Carte bleue 50 700 €). **À relire avant la soutenance** : chaque montant est daté de sa page.

### Lacunes connues (à ne pas cacher)
- Espagne : aucun passage sur l'asile/protection (la page du ministère de l'Intérieur n'a pas pu être lue) ni sur le séjour de longue durée.
- Allemagne : le motif « visite » ne décrit que la procédure Schengen (la page ne liste pas les motifs touristiques/affaires) ; « protection » = 1 seul passage (BAMF).
- Questions d'évaluation écrites par nous : la mesure est optimiste. À remplacer/compléter par des questions écrites par un humain.
- Chine : études, visite, travail et famille, à partir du site de l’ambassade de Chine au Maroc (voir `docs/07_COUVERTURE.md`).

## Serveur MCP (décembre 2026)

`cd src && python -m smart_immigration.mcp_server` démarre un serveur MCP (stdio). Un client MCP (Claude Desktop, un agent LangGraph) peut alors appeler quatre outils, tous **en lecture seule** :

| Outil | Ce qu'il fait | Chaîne |
|---|---|---|
| `search_rules(question, country, pathway?)` | Réponse sourcée du RAG + verdict du Contrôleur (ok / review / blocked) | Connaissance |
| `list_coverage()` | Pays et motifs disponibles | Connaissance |
| `assess_study_permit_ca(profile)` | Verdicts des règles (code) du permis d'études canadien | Dossier (appel en lecture du code de Hicham) |
| `get_checklist(profile)` | Liste des pièces à fournir / à confirmer | Dossier (idem) |

Volontairement **absents** : comptes, identité (CIN, visage), demandes des candidats, décisions du consultant. Le texte renvoyé par `search_rules` vient de pages web : c'est une donnée, jamais une instruction.
Exemple de configuration Claude Desktop : `{"mcpServers": {"smart-immigration": {"command": "python", "args": ["-m", "smart_immigration.mcp_server"], "cwd": "C:\\Users\\PC\\smart-immigration\\src"}}}`.
