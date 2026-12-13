#!/bin/sh
# Au démarrage du conteneur web : migrations, fichiers statiques, contrôle
# de configuration, puis la commande demandée (gunicorn par défaut).
set -e
python manage.py migrate --noinput
python manage.py collectstatic --noinput
python manage.py check --deploy
exec "$@"
