# DCS Acceptance Module (FARM Stack)

## Démarrage
```bash
docker compose up --build -d
docker compose exec backend python -m app.seed   # données de démo
# UI : http://localhost:5173   API : http://localhost:8000/docs
```
## Dev local
- Backend : `cd backend && pip install -r requirements.txt && uvicorn main:app --reload` (MongoDB en replica set `rs0`)
- Frontend : `cd frontend && npm install && npm run dev`
- Tests : `cd backend && PYTHONPATH=. pytest`

## Notes
- `SABRE_MOCK=true` simule l'hôte central ; brancher le vrai contrat dans `core/sabre_client.py`.
- `iata_parser.py` : BCBP/BSM/LDM/PECTAB simplifiés – à valider contre les PECTAB et standards IATA de votre compagnie.
- Le pont CUPPS attend un démon local sur `ws://localhost:9001/cupps` (messages `{"type":"MRZ","data":{...}}` en entrée, `{"type":"PRINT_ATB","payload":"..."}` en sortie).
- Change Streams MongoDB ⇒ replica set obligatoire (géré dans docker-compose).

## Vols et listes passagers
- **Choix du vol** en haut de l'écran : une date, puis un vol de cette date. L'adresse de la page garde le choix, donc un rechargement retombe sur le même vol.
- Le seed crée le vol de démo AA123 (11/12/2026) et **deux vols du jour** remplis par une PNL. AA301 part environ 35 min après le seed, pour voir les alertes.
- **Créer un vol** (superviseur) : onglet **Vols** → « + Nouveau vol » (numéro, date, heure de départ UTC, escales, appareil). Le vol est créé vide.
- **Importer les passagers** (superviseur, vol ouvert) : onglet **Vol** → « Liste passagers ». Collez une **PNL** (liste complète) ou une **ADL** (sections ADD / DEL / CHG), cliquez sur **Vérifier**, puis sur **Importer**.
  - La classe de réservation donne la cabine (`booking_classes` dans `airline.json`).
  - Un titre enfant (MSTR, MISS, CHD) ajoute le service CHLD.
  - **Un passager déjà accepté n'est jamais supprimé ni changé de cabine par une liste** : il est signalé « à vérifier ».
  - Format simplifié, décrit en tête de `backend/app/core/pnl.py`, à valider avec la compagnie.

## Tableau de bord superviseur (onglet Vols)
Tous les vols d'une journée, mis à jour toutes les 10 s : départ et compte à rebours, appareil, statut, remplissage (réservés et acceptés), acceptés, à bord, bagages. Un clic ouvre le vol.

Alertes affichées :

| Alerte | Niveau |
|---|---|
| Passagers acceptés sans siège | critique |
| Heure de départ dépassée | critique |
| Passagers non embarqués à moins de 20 min | critique |
| Enregistrement encore ouvert à moins de 45 min | avertissement |
| APIS non vérifié | information |

## Lien avec l'hôte (Sabre)
- Chaque appel à l'hôte est **journalisé** (opération, durée, résultat), sans donnée personnelle : pour le passeport, le journal indique seulement s'il y en avait un.
- Une compensation qui échoue (annulation après perte de verrou, retour à l'ancien appareil) entre dans une **file de reprise automatique**. Elle est rejouée avec des délais croissants (1 min, puis 2, 5, 10… jusqu'à 16 h), et marquée **ABANDONNÉE** après 10 essais.
- Suivi par le superviseur : onglet **Vol** → « Échanges avec l'hôte », avec le bouton « Relancer maintenant ». API : `/api/v1/host/exchanges`, `/api/v1/host/outbox`.

## Pont CUPPS (matériel des postes)
- Protocole entre l'interface et le démon du poste : `tools/cupps_bridge/PROTOCOLE.md`.
- `tools/cupps_bridge/bridge.py` est un pont générique qui délègue le matériel à un *backend* interchangeable : `console` pour les essais, `cupps_platform` pour la plateforme de l'aéroport (étapes décrites, **à compléter**).
- Test de conformité de n'importe quel démon : `python tools/cupps_bridge/contract_test.py ws://localhost:9001/cupps [--sim http://localhost:9001]`. Le simulateur passe 15 vérifications sur 15.
- Une imprimante en panne renvoie un refus explicite, affiché à l'agent. Pour l'essayer : bouton « Simuler une panne » du simulateur.

## Configuration de la compagnie
Toutes les valeurs propres à la compagnie sont dans **`backend/config/airline.json`** (valeurs de démonstration à remplacer) :
- `airline` : code IATA et code numérique (plaques bagages) ;
- `booking_classes` : classe de réservation (PNL/ADL) vers la cabine du plan ;
- `baggage` : devise, poids maximum en soute, franchise par cabine, tarifs d'excédent ;
- `exit_row_ineligible_ssr` : services spéciaux interdits en rang d'issue de secours ;
- `messages` : adressage Type B (émetteur, destinataires par type de message, priorité). Vide = messages sans en-tête ;
- `aircraft` : plans cabine (LOPA) par type d'appareil. Pour chaque section : cabine, rangs `[premier, dernier]`, `skip_rows` (ex. `[13]`), lettres, allée, rangs d'issue, sièges bloqués.

Le fichier est **vérifié au démarrage** : une erreur empêche le serveur de démarrer, avec un message précis. Pour le vérifier avant :
```bash
docker compose exec backend python -m app.core.airline_config
```
Après une modification : `docker compose up -d --build backend`. Autre emplacement : variable `AIRLINE_CONFIG`.
Les **formats** des messages (LDM, PSM, PTM, BSM) restent simplifiés dans `backend/app/core/iata_parser.py` : à valider contre les spécifications IATA (AHM, Rés. 740) et les exigences de la compagnie.

## Passage en production
**Procédure complète : `deploy/DEPLOIEMENT.md`** (serveur, HTTPS automatique avec Caddy, aucun port interne exposé, sauvegardes MongoDB toutes les 6 h avec restauration, journaux limités, serveur sans droits root). Points clés :
1. Dans `backend/.env` : `APP_ENV=production` et `AUTH_SECRET=<valeur générée>` :
   ```bash
   docker compose exec backend python -m app.admin gen-secret
   ```
   En production, le serveur **refuse de démarrer** si `AUTH_SECRET` est absent ou trop court (32 caractères minimum).
2. Créez vos agents, dont au moins un superviseur, puis supprimez ceux de démo :
   ```bash
   docker compose exec backend python -m app.admin add CHEF1 "Chef d'escale" SUPERVISOR   # PIN demandé (6 chiffres min. en production)
   docker compose exec backend python -m app.admin remove-demo
   docker compose exec backend python -m app.admin list
   ```
   Autres commandes : `set-pin`, `disable`, `enable`. Changer un PIN ou désactiver un compte **révoque ses sessions ouvertes**. Le système refuse de rester sans superviseur actif.
3. En production, `python -m app.seed` (données de démonstration) est désactivé.
4. `SABRE_MOCK=false` et `SABRE_TOKEN` pour parler au vrai hôte (un avertissement s'affiche au démarrage sinon).

## Agents et rôles
L'interface demande une connexion (identifiant + PIN). **Après l'installation, lancez `docker compose exec backend python -m app.seed` : il crée le vol de démo ET les agents.**

| Agent (démo) | PIN | Rôle | Peut faire |
|---|---|---|---|
| COMPTOIR1 | 1111 | Guichet | accepter (seul ou en groupe), changer de siège, bagages, annuler |
| PORTE1 | 2222 | Porte | embarquer/débarquer, changer de siège d'un passager déjà accepté, bagage de porte |
| SUPER1 | 9999 | Superviseur | tout, plus fermeture, départ, changement d'appareil, journal des actions |

- PIN stockés hachés (PBKDF2) ; compte verrouillé 5 minutes après 5 échecs.
- Jeton signé valable 12 h, révoqué si le PIN change ou si le compte est désactivé. Voir « Passage en production ».
- Toutes les actions sont journalisées (`GET /api/v1/flights/{id}/audit`, onglet Vol pour le superviseur).

## Parcours d'un vol (onglets Guichet, Porte, Vol)
1. **Guichet** : acceptation avec passeport (APIS), siège, **bagages** (franchise Y 1 × 23 kg, J 2 × 32 kg, excédent à confirmer, étiquette imprimée, BSM). Un dossier à plusieurs passagers (ex. PNR `FAM001`, famille PETIT) s'accepte en une fois, côte à côte. Un passager avec un service spécial (enfant `CHLD`, fauteuil `WCHR`…) est refusé en rang d'issue de secours.
2. **Vol → Fermer l'enregistrement** (superviseur) : plus de nouvelle acceptation ; changements de siège encore possibles.
3. **Porte** : scan de la carte (simulateur : « Scanner à la porte »). Refus en cas de double scan, de carte d'un autre vol, de carte périmée après changement de siège. Embarquement manuel et débarquement possibles.
4. **Vol → Départ du vol** : les acceptés non embarqués sont listés ; leur débarquement libère leur siège et décharge leurs bagages (BSM DEL). Envoi des LDM, PSM et PTM finaux. Ensuite plus aucune modification.

Franchises, tarifs, plans cabine : voir « Configuration de la compagnie ».

## Plans cabine et changement d'appareil
- Les plans sont définis par type d'appareil dans `backend/config/airline.json` (démo : B738, A320, E190, avec cabines J et Y, rangs d'issue et sièges bloqués). Remplacez-les par les plans réels (LOPA) de la compagnie.
- Au check-in, un passager ne peut prendre qu'un siège de sa cabine (409 sinon). Dans l'interface, les sièges des autres cabines sont grisés.
- **Changement d'appareil** : panneau en bas de l'écran, ou `POST /api/v1/flights/{id}/equipment-change` avec `{"aircraft_type": "E190", "apply": false}`. `apply: false` donne une simulation et ne modifie rien ; `apply: true` applique le changement.
- **Règles de réaffectation** :
  - les passagers embarqués passent en premier, puis les autres par ordre d'acceptation ;
  - chacun garde son siège s'il existe toujours dans la même cabine ;
  - sinon, il reçoit le siège libre le plus proche dans sa cabine (même rang si possible, même type hublot/couloir) ;
  - personne n'est placé d'office en rang d'issue de secours (l'éligibilité doit être vérifiée par l'agent) ;
  - si la cabine est pleine, les moins prioritaires restent acceptés **sans siège**, à replacer avec le bouton « Replacer ».
- Les passagers déplacés doivent recevoir une nouvelle carte (bouton « Réimprimer » dans le rapport). Un LDM est réémis.
- Le changement est refusé (409) si une acceptation a modifié le vol pendant le calcul (compteur `seat_map_version`) : il suffit de relancer.
- Les passagers d'un même dossier sont rapprochés autant que possible.
- **Sabre** : le changement (nouvel appareil et sièges réaffectés) est transmis à l'hôte **avant** d'être appliqué. Si Sabre refuse, rien n'est modifié (502). Si le vol change localement entre-temps, Sabre est remis sur l'ancien appareil (compensation) et le changement est à relancer (409) ; si cette compensation échoue, le message demande une régularisation manuelle (503). Contrat d'API à adapter dans `sabre_client.py`.

## Simulateur CUPPS (sans matériel)
Le simulateur du lecteur de passeport et de l'imprimante démarre avec les autres services (`docker compose up`, service `cupps`). Rien à installer.

1. Ouvrez l'interface (port 5173) et connectez-vous : l'indicateur « Pont CUPPS » est 🟢.
2. Cliquez sur **« ouvrir le simulateur »** : la page de pilotage s'ouvre dans un nouvel onglet (`/cupps-sim/`).
3. Ses boutons envoient un passeport à l'interface :
   - DUPONT ou MARTIN conformes ;
   - DUPONT avec un passeport qui expire bientôt (rejet TIMATIC) ;
   - DURAND, absent du vol (refus 422) ;
   - ou un passeport personnalisé.
4. Les cartes d'embarquement et étiquettes bagages imprimées s'affichent sur cette même page. Chaque carte a un bouton **« Scanner à la porte »** (et « … carte d'un autre vol » pour tester un refus) : la lecture arrive dans l'onglet Porte.

Hors Docker (`npm run dev`) : lancez `python tools/cupps_sim/cupps_sim.py` ; Vite relaie `/cupps` et `/cupps-sim/` vers le port 9001.

**En production au guichet**, l'interface doit parler au vrai démon CUPPS du poste et non au simulateur : construisez le frontend avec `VITE_CUPPS_URL=ws://localhost:9001/cupps`. Le lien vers le simulateur disparaît alors. Le format des messages (`MRZ`, `PRINT_ATB`) est propre à ce projet : le démon réel doit le traduire vers l'interface de la plateforme CUPPS de l'aéroport.

## Tests
**Tous les tests, y compris WebSocket (vrai MongoDB)**, en une commande depuis `DCS-main` :
```bash
./scripts/test.sh               # démarre la stack, recrée les données de démo, lance pytest
./scripts/test.sh -k websocket  # options passées à pytest
```
Dans ce mode (`DCS_REQUIRE_STACK=1`), une stack injoignable fait **échouer** les tests au lieu de les ignorer.

**Automatiquement sur GitHub** : copiez `.github/workflows/dcs-tests.yml` dans `.github/workflows/` à la **racine du dépôt** ; les tests tournent à chaque push (onglet Actions). Le fichier fonctionne que le projet soit à la racine ou dans un sous-dossier `DCS-main`.

À la main, stack lancée : `cd backend && pip install -r requirements.txt && PYTHONPATH=. pytest -v`. Variables : `API_URL` (défaut http://localhost:8000), `TEST_MONGO_URI` (défaut `mongodb://localhost:27017/?directConnection=true`).

## Règles d'acceptation (révision du 19/12/2026)
- **APIS** : `apis_verified` ne passe à `true` que si le passeport a été scanné (`document` dans la requête de check-in). Le nom lu doit correspondre au dossier, sinon 422. Les données du passeport sont enregistrées et transmises à Sabre ; leur date d'expiration prime pour le contrôle TIMATIC.
- **Verrou perdu** : si le siège n'est plus verrouillé au nom du passager quand Sabre répond, l'enregistrement est annulé chez Sabre (`sabre_cancel_call`) et la réponse est 409. Si cette annulation échoue, la réponse est 503 avec le numéro de séquence, pour une régularisation manuelle.
- **Changement de siège** : l'ancien siège n'est libéré qu'une fois le nouveau confirmé.
- **Même siège redemandé** par un passager déjà `CKIN` : la réponse est idempotente (même séquence, PECTAB régénéré) au lieu d'un 409.
- **Réimpression** : `GET /api/v1/flights/{id}/passengers/{pax_id}/boarding-pass`, plus un bouton « Réimprimer » dans l'interface.
- **Annulation** : seulement depuis `CKIN` (409 si `BOOKED` ou `BOARDED`). Sabre est prévenu en premier, puis un BSM `DEL` et un LDM recalculé sont émis.
