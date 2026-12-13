#!/bin/sh
# Au démarrage du conteneur web : migrations, fichiers statiques, contrôle
# de configuration, puis la commande demandée (gunicorn par défaut).
set -e
# Sans limite de temps par requête : une migration peut être longue.
DB_STATEMENT_TIMEOUT_MS=0 python manage.py migrate --noinput
python manage.py collectstatic --noinput
python manage.py check --deploy
exec "$@"
