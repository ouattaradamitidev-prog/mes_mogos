# Image de l'application : Django servi par gunicorn.
# nginx (voir docker-compose.yml) sert /static/ et transmet le reste.
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt requirements-prod.txt ./
RUN pip install -r requirements-prod.txt

COPY . .

# Utilisateur sans droits d'administration ; médias dans un volume.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /app/media_private /app/staticfiles \
    && chown -R app:app /app/media_private /app/staticfiles
USER app

EXPOSE 8000
ENTRYPOINT ["sh", "deploy/entrypoint.sh"]
# Nombre de processus et de fils réglables dans .env (config/gunicorn.conf.py).
CMD ["gunicorn", "-c", "config/gunicorn.conf.py", "config.wsgi:application"]
