# 04 — Comptes, base de données et vérification d'identité (Ilyass)

Code : `src/smart_immigration/accounts/` · Interface : `frontend-app/` · Tests : `tests/accounts/`.

## Scénario d'authentification

### Candidat — le compte n'est créé qu'APRÈS la vérification d'identité
1. **Informations** : nom, email, mot de passe (10 caractères min.), **CIN** (1 à 3 lettres + 6 à 8 chiffres, ex. `AB123456`).
2. **CIN** : envoi d'une photo ou d'un scan net du recto.
3. **Vérification en direct (webcam)** : une seule photo, prise en direct par la caméra (compte à rebours de 3 secondes, visage de face). Aucun geste à faire.
4. **L'agent d'identité** contrôle : CIN lisible avec un visage ; photo nette avec un seul visage, regardant la caméra ; visage webcam = visage de la CIN ; **numéro de CIN saisi retrouvé sur l'image (OCR)** ; photo en direct différente du fichier de la CIN.
5. **Tout est bon** → le compte est créé (identité « vérifiée »), un email de confirmation est envoyé. **Sinon aucun compte n'est créé** : raisons affichées, nouvel essai avec un nouveau défi (un défi ne sert qu'une fois).
6. **Confirmation de l'email** (lien) puis connexion. Le **passeport est facultatif** et s'ajoute plus tard (profil ou demande).

### Consultant
Création avec **code d'invitation** (pas de CIN, pas de vérification d'identité), puis connexion. Il **examine les demandes d'immigration et décide** (approuver / compléter / refuser, motif obligatoire). Il ne vérifie jamais les comptes : c'est l'agent.

### Règles communes
- Mot de passe argon2 ; session 8 h en cookie HttpOnly ; blocage 15 min après 5 mots de passe faux.
- **Essais d'identité** : 5 échecs par CIN (ou 20 par adresse réseau) par fenêtre de 30 min, puis blocage temporaire.
- **Mot de passe oublié** : lien par email valable 1 h, utilisable une seule fois ; même réponse que le compte existe ou non.
- CIN et passeport **chiffrés** en base ; une CIN = un seul compte ; seul le masque (`*****456`) est renvoyé.
- Un défi webcam ne sert qu'une fois (anti-rejeu) et expire après 5 min.
- Photos (CIN + image webcam de face) conservées en base ; journal d'audit.

## Profil réutilisable du candidat
Le candidat remplit « Mon profil » une seule fois ; chaque nouvelle demande est préremplie, et il peut encore corriger avant l'envoi.
- **Informations** : 14 champs qui restent vrais d'une demande à l'autre (nationalité, études, langues, expérience, financement…). La date de départ, la durée et le projet restent propres à chaque demande.
- **Documents** : 15 au maximum, PDF / JPG / PNG, 5 Mo chacun. Le type est vérifié sur le contenu du fichier. Les catégories servent au rangement : ce n'est **pas** une liste officielle de pièces exigées.
- **Passeport** : à l'ajout, `accounts/passport.py` lit le numéro et la date d'expiration dans les deux lignes de code en bas de la page, et vérifie leurs chiffres de contrôle (norme OACI 9303). Le candidat confirme avant l'enregistrement ; lecture douteuse = il saisit lui-même. La date préremplit ensuite les critères de la demande. La mention « SPÉCIMEN » n'est plus exigée (décision du 30 décembre 2026). Exemple fictif : `data/demo/passeport_specimen.pdf`.
- **À l'envoi** : les documents cochés sont **copiés** dans la demande. Modifier le profil ensuite ne change pas une demande déjà envoyée. Le consultant voit seulement les documents joints, pas le profil.
- Une réponse nouvelle ou corrigée dans une demande ne va dans le profil que si le candidat coche la case.
- Code : `accounts/profile.py`, `frontend-app/src/Profile.jsx`, `tests/accounts/test_profile.py`. Quatre nouvelles tables créées au démarrage, aucune ancienne table modifiée.
- Limite : réponses et documents ne sont pas chiffrés en base (comme les demandes) . Un vrai document doit donc rester sur le PC de la démo, avec l'accord de la personne, et être supprimé ensuite. Aucun document réel dans le dépôt.

## Rendez-vous payants avec un consultant
- Une heure, du lundi au vendredi, 8h à 16h (dernier créneau : 15h), jusqu'à 60 jours à l'avance. Un seul agenda pour toute la plateforme.
- Un créneau pris est indisponible pour les autres candidats. Une contrainte unique en base refuse deux réservations simultanées. L'écran ne dit jamais qui a réservé.
- **300 DH** (tarif fixé par l'équipe, pas un frais officiel). Le créneau est gardé 15 minutes ; sans paiement, il redevient libre. Un seul rendez-vous à venir par candidat.
- **Le paiement est simulé** (`accounts/payments.py`) : aucun argent débité, aucun numéro de carte demandé ni enregistré. Un vrai encaissement demande un contrat avec un prestataire de paiement.
- Remboursement (simulé) si le consultant annule, ou si le candidat annule au moins 24 heures avant.
- Limites : heures de l'ordinateur qui fait tourner l'application ; jours fériés non connus ; pas d'e-mail de rappel ni de lien vidéo.
- Code : `accounts/appointments.py`, table `appointments`, `frontend-app/src/Appointments.jsx`, `tests/accounts/test_appointments.py`.

## Tableau de bord du consultant
- Demandes par jour (30 jours), par mois (12 mois) et par année ; pays, motifs, états. Des comptages seulement, aucun nom (`accounts/stats.py`).
- Demandes fictives pour la démo (PowerShell, à la racine) : `$env:DEMO_MODE = "1"; python scripts/create_demo_requests.py`. Pour les retirer : ajouter `--supprimer`. L'écran indique leur nombre. Leur répartition est inventée.

## Compatibilité d'une demande
- Critères remplis ÷ tous les critères du parcours, arrondi vers le bas. Une information manquante n'est pas comptée comme remplie. Les critères ont tous le même poids.
- Ce n'est **pas** une chance d'acceptation : seule l'administration décide, et nous n'avons pas de données pour la prédire.
- Calculée d'après les réponses du candidat, puis d'après les données confirmées après la relecture du consultant. Sans règle en code pour le parcours : « non évaluée ». Visible seulement par le consultant.

## Champs obligatoires d'une demande
Liste dans `accounts/required.py`, utilisée par le formulaire (étoile rouge, étape bloquée) et revérifiée par le serveur (erreur 422 avec les champs manquants).
- C'est **notre choix de formulaire**, pas une règle officielle d'immigration.
- Toujours : projet, nationalité, résidence, situation actuelle. Sauf pour « protection » et « autre » : date de départ, financement, fonds disponibles. Le reste dépend du motif.
- « Protection » ne demande que projet, nationalité et résidence.
- Les critères officiels Canada–Études restent facultatifs (« Je ne sais pas ») : une réponse absente y vaut `UNKNOWN`.

## Emails
Sans `SMTP_HOST`, les emails **s'affichent dans la console du serveur** (mode développement) : copier le lien. Pour un vrai envoi : `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`. `APP_URL` = adresse de l'interface (par défaut `http://localhost:5173`). `REQUIRE_EMAIL_CONFIRMATION=0` désactive la confirmation (tests).

## Modèles de visage (obligatoires pour la vérification réelle)
`python scripts/download_face_models.py` télécharge OpenCV YuNet (détection) et SFace (comparaison) dans `models/` (ignoré par Git). Sans eux, l'inscription répond « 503 » et **ne crée jamais de compte**.

## Limites à annoncer honnêtement
- Une seule photo en direct ne prouve pas que la personne est vivante : **une photo ou une vidéo présentée devant la caméra pourrait tromper** le contrôle. Ce n'est pas un test anti-fraude certifié.
- Les seuils (ressemblance 0,363, référence OpenCV ; visage de face 0,35) sont à **ajuster avec de vraies captures** ; ils sont dans `identity.py` et `liveness.py`.
- La règle OCR dépend de la qualité de lecture de la CIN ; si l'OCR n'est pas installé elle est ignorée (notée dans le journal).
- Format de CIN tiré d'une seule source (à confirmer sur une vraie CIN) ; format du passeport non vérifié (validation souple).
- Tests faits sur SQLite et avec de faux modèles de visage ; **PostgreSQL et modèles réels à tester** sur votre machine.
- Photos stockées en base : acceptable pour la démo, à chiffrer pour un vrai usage (loi 09-08 / CNDP). Données fictives ou consenties uniquement.

## Lancer
- Backend : `cd src && uvicorn smart_immigration.api:app --reload`
- Interface (dev) : `cd frontend-app && npm install && npm run dev` → http://localhost:5173
- Interface servie par l'API : `cd frontend-app && npm run build` → http://127.0.0.1:8000/app/
- Compte candidat de démo, sans caméra (PowerShell, à la racine) : `$env:DEMO_MODE = "1"; python scripts/create_demo_candidate.py` → affiche l'email et le mot de passe ; refuse si `DEMO_MODE` n'est pas `1`.
- Tests : `pytest -q`

## À faire plus tard
« Complément demandé » (le candidat modifie sa demande) · visibilité / attribution des demandes (décision de Hicham) · chiffrement des photos · vrai test anti-fraude.
