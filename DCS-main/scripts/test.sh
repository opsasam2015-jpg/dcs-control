#!/usr/bin/env bash
# Lance la stack Docker, recrée les données de démo et exécute TOUS les tests,
# y compris ceux qui ont besoin du vrai MongoDB (WebSocket / Change Streams).
#   ./scripts/test.sh                 # tous les tests
#   ./scripts/test.sh -k websocket    # options passées à pytest
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== Démarrage de la stack"
docker compose up -d --build

echo "== Attente de l'API (http://localhost:8000/health)"
for i in $(seq 1 60); do
  if curl -fs http://localhost:8000/health >/dev/null 2>&1; then break; fi
  if [ "$i" = 60 ]; then echo "API toujours injoignable :"; docker compose logs --tail 40 backend; exit 1; fi
  sleep 2
done

echo "== Données de démo (vol + agents)"
docker compose exec -T backend python -m app.seed

echo "== Vérification de la configuration compagnie"
docker compose exec -T backend python -m app.core.airline_config

echo "== Tests du serveur"
python -m pip install -q -r backend/requirements.txt
(cd backend && DCS_REQUIRE_STACK=1 PYTHONPATH=. python -m pytest -v -rs "$@")

echo "== Conformité du pont CUPPS (simulateur)"
python tools/cupps_bridge/contract_test.py ws://localhost:9001/cupps --sim http://localhost:9001
