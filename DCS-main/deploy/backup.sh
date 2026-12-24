#!/bin/bash
# Sauvegarde périodique de la base DCS (service « backup » du compose de production).
set -u
INTERVAL=$(( ${BACKUP_INTERVAL_HOURS:-6} * 3600 ))
KEEP=${BACKUP_KEEP_DAYS:-14}
while true; do
  f="/backups/dcs_$(date -u +%Y%m%d_%H%M%S).archive.gz"
  if mongodump --host mongo --db dcs --archive="$f.tmp" --gzip --quiet; then
    mv "$f.tmp" "$f" && echo "$(date -u +%FT%TZ) sauvegarde OK : $f ($(du -h "$f" | cut -f1))"
  else
    rm -f "$f.tmp"; echo "$(date -u +%FT%TZ) ÉCHEC de la sauvegarde" >&2
  fi
  find /backups -name 'dcs_*.archive.gz' -mtime +"$KEEP" -delete
  sleep "$INTERVAL"
done
