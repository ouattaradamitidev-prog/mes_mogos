#!/bin/sh
# Sauvegarde de la base de données, chaque jour (service « backup » de
# docker-compose.yml). Les copies sont écrites dans ./sauvegardes sur le
# serveur et gardées BACKUP_KEEP_DAYS jours (14 par défaut).
#
# IMPORTANT : une copie qui reste sur le même serveur ne protège pas d'une
# panne de disque ou de la perte du serveur. Copiez le dossier ./sauvegardes
# ailleurs (stockage S3, autre serveur) : voir README, « Sauvegardes ».
#
# Restaurer : gunzip -c sauvegardes/mesmogos-AAAAMMJJ-HHMM.sql.gz \
#   | docker compose exec -T db psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"
set -eu
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
INTERVAL="${BACKUP_INTERVAL_SECONDS:-86400}"
mkdir -p /sauvegardes
while true; do
    name="/sauvegardes/mesmogos-$(date +%Y%m%d-%H%M).sql.gz"
    if pg_dump --no-owner --clean --if-exists -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB" | gzip > "$name.tmp"; then
        mv "$name.tmp" "$name"
        echo "Sauvegarde écrite : $name"
    else
        rm -f "$name.tmp"
        echo "ÉCHEC de la sauvegarde" >&2
    fi
    find /sauvegardes -name 'mesmogos-*.sql.gz' -mtime +"$KEEP_DAYS" -delete
    sleep "$INTERVAL"
done
