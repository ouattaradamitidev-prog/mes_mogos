"""Réglages de gunicorn, modifiables dans .env sans toucher au code.

Capacité = WEB_WORKERS × WEB_THREADS requêtes traitées en même temps (12 par
défaut). Les envois de fichiers (nginx) et le travail lent (worker) ne la
consomment pas. Repère courant : WEB_WORKERS = 2 × nombre de processeurs + 1.
Chaque fil garde une connexion à PostgreSQL : rester sous max_connections
(100 par défaut), worker compris.
"""

import os

bind = "0.0.0.0:8000"
workers = int(os.environ.get("WEB_WORKERS", "3"))
# Fils : un téléchargement ou une connexion lente occupe un fil sans bloquer
# le processus.
worker_class = "gthread"
threads = int(os.environ.get("WEB_THREADS", "4"))
# Processus bloqué plus longtemps : redémarré.
timeout = int(os.environ.get("WEB_TIMEOUT", "120"))
# Redémarrage régulier de chaque processus (avec un décalage aléatoire pour
# ne pas les redémarrer tous ensemble) : la mémoire reste stable.
max_requests = int(os.environ.get("WEB_MAX_REQUESTS", "2000"))
max_requests_jitter = 200
accesslog = "-"
