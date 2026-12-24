# Déploiement en production

Architecture : **Caddy** (HTTPS automatique) → **frontend** (nginx, interface) → **backend** (FastAPI) → **MongoDB**, plus un service de **sauvegarde**. Seuls les ports 80 et 443 sont ouverts. MongoDB et le serveur ne sont joignables que depuis le réseau interne Docker. Sur chaque poste de guichet et de porte tourne un **démon CUPPS** (`tools/cupps_bridge`).

Toutes les commandes se lancent depuis `DCS-main`. Pour les raccourcir :
```bash
alias dcs='docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod'
```

## 1. Prérequis
- Un serveur Linux avec Docker et Docker Compose, au moins 2 processeurs et 4 Go de mémoire.
- Un nom de domaine dont l'enregistrement DNS (A/AAAA) pointe vers ce serveur.
- Les ports 80 et 443 ouverts : le 80 sert à obtenir le certificat.

## 2. Configuration
```bash
cp deploy/.env.prod.example deploy/.env.prod
openssl rand -base64 48            # à coller dans AUTH_SECRET
nano deploy/.env.prod              # DOMAIN, ACME_EMAIL, AUTH_SECRET, SABRE_*, CUPPS_URL
```
- Remplissez `backend/config/airline.json` avec les valeurs de la compagnie, puis vérifiez-le :
  `python3 -m app.core.airline_config` depuis `backend/`, ou après le démarrage avec `dcs exec backend python -m app.core.airline_config`.
- Le fichier `deploy/.env.prod` contient des secrets : ne le versionnez pas (il est déjà dans `deploy/.gitignore`).

## 3. Premier démarrage
```bash
dcs up -d --build
dcs ps                              # tous les services « healthy » après 1 à 2 minutes
curl -s https://$DOMAIN/health      # {"ok":true}
```
Le serveur **refuse de démarrer** si `AUTH_SECRET` est trop court ou si `airline.json` est invalide : voir `dcs logs backend`.

## 4. Agents
Les données de démonstration (seed, agents COMPTOIR1, PORTE1, SUPER1) sont désactivées en production.
```bash
dcs exec backend python -m app.admin add CHEF1 "Chef d'escale" SUPERVISOR    # PIN demandé (6 chiffres minimum)
dcs exec backend python -m app.admin add GUICHET01 "Agent guichet" CHECKIN
dcs exec backend python -m app.admin list
```
Les vols se créent ensuite dans l'onglet **Vols** de l'interface, et leurs passagers s'importent par PNL ou ADL depuis l'onglet **Vol**.

## 5. Postes de guichet et de porte
Sur chaque poste, le navigateur ouvre `https://<DOMAIN>` et parle au démon CUPPS local (`CUPPS_URL`, par défaut `ws://localhost:9001/cupps`) :
```bash
pip install websockets
python tools/cupps_bridge/bridge.py --backend cupps_platform   # à compléter : voir tools/cupps_bridge/PROTOCOLE.md
python tools/cupps_bridge/contract_test.py                      # vérifie la conformité du démon
```

## 6. Exploitation
| Besoin | Commande |
|---|---|
| État des services | `dcs ps` |
| Journaux (100 Mo max par service) | `dcs logs -f backend` |
| Mise à jour du code | remplacer les fichiers, puis `dcs up -d --build` |
| Configuration compagnie modifiée | `dcs restart backend` (le fichier est monté, pas de reconstruction) |
| Sauvegarde immédiate | `dcs restart backup` (une sauvegarde au démarrage du service) |
| Sauvegardes | `deploy/backups/` : toutes les 6 h, conservées 14 jours (réglable dans `.env.prod`) |
| Restauration | `deploy/restore.sh deploy/backups/<fichier>` (demande confirmation) |
| Opérations Sabre en attente | onglet **Vol** → « Échanges avec l'hôte » (superviseur) |

**Copiez régulièrement `deploy/backups/` hors du serveur** : une sauvegarde sur le même disque ne protège pas d'une panne de ce disque.

## 7. Sécurité : points à connaître
- MongoDB n'a pas de mot de passe. Il n'est joignable que depuis le réseau interne Docker et n'expose aucun port. Pour aller plus loin, il faut activer l'authentification MongoDB (keyfile du replica set) et l'ajouter à `MONGO_URI`.
- Le simulateur CUPPS n'est pas déployé, et ses adresses répondent 404.
- En-têtes de sécurité HTTP (HSTS, nosniff, interdiction d'affichage dans un cadre) ajoutés par Caddy.
- Le serveur tourne sans droits root dans son conteneur.
