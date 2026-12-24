#!/bin/bash
# Restaure une sauvegarde : ./deploy/restore.sh deploy/backups/dcs_20261221_060000.archive.gz
# ATTENTION : remplace les données actuelles de la base dcs.
set -euo pipefail
cd "$(dirname "$0")/.."
f="${1:?usage : deploy/restore.sh <fichier .archive.gz>}"
[ -f "$f" ] || { echo "Fichier introuvable : $f"; exit 1; }
read -r -p "Remplacer TOUTES les données actuelles par $f ? Tapez RESTAURER : " ok
[ "$ok" = "RESTAURER" ] || { echo "Abandon."; exit 1; }
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod exec -T mongo \
  mongorestore --archive --gzip --drop --nsInclude 'dcs.*' < "$f"
echo "Restauration terminée. Redémarrez le serveur : docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod restart backend"
