# Mes Môgôs — MVP

SaaS d'invitations et de galeries pour événements (mariage, anniversaire, baptême,
funérailles…), d'après le cahier des charges de ROOT STUDIO | IT (décembre 2026).
Développé et édité par **ROOT STUDIO | IT**, Abidjan.

Django 6 + templates + HTMX, sans application mobile : tout se passe dans le
navigateur du téléphone.

## Démarrer en local

```powershell
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py seed_demo
.venv\Scripts\python manage.py runserver
```

- Démo : http://localhost:8000/mariage-awa-et-yao/
- Organisateur de démo : `07 00 00 00 01`. En local, les codes SMS **et les e-mails**
  s'affichent dans le terminal du serveur.
- Admin de l'équipe : `/equipe-root/` (créer un compte avec `manage.py createsuperuser`).
- Tests : `.venv\Scripts\python manage.py test tests`

## Ce qui est fait (MVP du cahier des charges)

| Module | État |
|---|---|
| Comptes | Pour les organisateurs et leur équipe seulement (les invités n'ont pas de compte). Un compte = un numéro. Connexion par code SMS (code haché, 5 essais, expiration 10 min, renvoi limité) ; chaque code a un usage (connexion, changement de numéro, récupération, e-mail) et n'est pas interchangeable |
| Numéros | Numéro ivoirien : 10 chiffres et mobile (01, 05, 07), sinon message clair (un fixe ne recevrait pas le code) ; numéros étrangers acceptés (diaspora) |
| SMS | Texte converti en alphabet standard avant l'envoi (ê→e, ô→o, ç→c, tiret long→-) : 160 caractères par SMS au lieu de 70, souvent 1 SMS facturé au lieu de 2 ; é, è, à, ù gardés ; texte gardé tel quel s'il contient un caractère sans équivalent (emoji) |
| Application installable (PWA) | Manifest `static/site.webmanifest` (démarre sur `/tableau/`), icônes dans `static/pwa/` (carton avec QR code), bouton « Installer l'app » quand le navigateur le propose (sur iPhone : Partager → Sur l'écran d'accueil). Service worker du site `/sw.js` (`events/views_app.py`, `templates/app_sw.js`), pour les comptes connectés et sur la page d'un invité dont le lien est ouvert : fichiers du site gardés, page « hors ligne » listant les invitations gardées, page de l'invité (`/i/<jeton>/`) et image de son carton gardées à chaque ouverture et affichées sans réseau, effacées si l'accès est perdu (lien remplacé, invité retiré) ; rien d'autre n'est gardé. Les pages vues sans être connecté effacent les données de scan, jamais les cartons des invités. La page de scan garde son propre service worker |
| Base de données | PostgreSQL : connexion gardée 60 s par thread (`DB_CONN_MAX_AGE`, vérifiée avant réutilisation), requêtes arrêtées après 30 s (`DB_STATEMENT_TIMEOUT_MS`, sans limite pour `migrate`) ; unicités en `UniqueConstraint`, dont un index unique partiel « un seul paiement en attente par événement ». Import en masse en une transaction (tout ou rien) avec insertions groupées ; tableau de bord et dépôt de photos à nombre de requêtes fixe |
| Adresses d'événement | Les adresses fixes du site sont réservées (vérifié par un test). Une adresse changée reste valable : l'ancienne redirige vers la nouvelle (`EventSlugAlias`, middleware `OldEventAddressMiddleware`) et ne peut pas être reprise par un autre événement |
| Paiements (administration) | Statut, montants et formule en lecture seule ; validation manuelle par l'action « Valider le paiement », qui passe par `mark_paid`. Le webhook transmet la requête entière au backend (`verify(request)` renvoie un `WebhookResult`) et refuse un montant différent du montant attendu |
| Photo de couverture | 10 Mo et 40 mégapixels au plus, enregistrée réduite (1 600 px, JPEG) : légère pour les invités sur mobile et pour la génération des cartons. Accompagnants : 10 au plus par invité |
| Scan hors ligne | Un carton laissé entrer hors ligne alors qu'il était déjà entré par une autre entrée est signalé à la synchronisation (alerte orange sur le téléphone, journal) ; un même scan renvoyé n'est pas un doublon |
| Rapports d'erreur | Codes, numéros, e-mails, noms et listes collées masqués dans les e-mails d'erreur (`config/reporting.py`) ; sessions expirées effacées par `purge_expired` |
| Archivage | Un événement payé « supprimé » est archivé comme en fin de conservation (`events/retention.py:archive_event`) : médias, couverture, image du carton supprimés, invités anonymisés, paiements gardés. Un événement archivé est en lecture seule (toute modification refusée en 403) |
| Équipe | Liens d'invitation à usage unique même en cas de validation simultanée ; seul l'organisateur principal nomme ou retire les co-organisateurs |
| Cartons | Gardés en cache sur disque (`CACHES["cards"]`, dossier `CARD_CACHE_DIR`, partagé par les processus gunicorn, 1 500 cartons au plus) tant que rien de ce qui s'affiche ne change : nom, accompagnants, table et QR code de l'invité, événement, cérémonies, modèle, images (ouvrir le carton ou recevoir le SMS des photos ne le redessine pas) ; cartons périmés (6 h) effacés du disque par `purge_expired` |
| Quota de stockage | Compte l'espace réellement occupé : original et versions réduites |
| Politique de sécurité du contenu | Sur toutes les pages (`SECURE_CSP`) : scripts du site et de cdn.jsdelivr.net (animations de l'accueil), scripts intégrés avec nonce, aucun `onclick` dans les pages (`static/js/app.js` gère `data-confirm`) ; image et vidéo de l'accueil autorisées depuis leurs hôtes actuels, à rapatrier dans `static/` |
| Limites d'envoi | Avant chaque code (SMS ou e-mail) : 1 par minute et par usage, 5 par heure et 10 par jour par numéro, 60 par heure et 300 par jour par adresse IP (sauf codes des invités : ils ne partent que vers des numéros de la liste, et des centaines d'invités partagent souvent la même adresse), plafond de 3 000 codes SMS de connexion par jour pour la plateforme et plafond séparé de 3 000 codes invités (`GUEST_SMS_CODES_DAILY_MAX`) : un grand mariage ne bloque pas les connexions ; plafond de codes invités propre à chaque événement (3 par invité de la liste, 50 au minimum, `GUEST_SMS_CODES_PER_GUEST`, `GUEST_SMS_CODES_PER_EVENT_MIN`) : un seul événement ne peut pas épuiser le plafond commun des autres clients ; numéro bloqué 24 h après 10 codes faux. Réglables par variables d'environnement ; comptés en base (`accounts/limits.py`) |
| Sessions | Changement de numéro et récupération ferment les sessions des autres appareils ; bouton « Déconnecter mes autres appareils » |
| Nouvel appareil | Pour un compte avec e-mail confirmé, une connexion depuis un appareil inconnu demande aussi un code par e-mail (protège contre une puce réattribuée) ; appareil reconnu un an (cookie signé) |
| Suppression du compte | `/compte/supprimer/` : anonymisation (numéro, nom, e-mail, rôles) ; refusée tant que l'utilisateur organise un événement non archivé |
| Profil organisateur | Au premier événement : nom complet, e-mail, acceptation des conditions (date enregistrée), entreprise facultative ; demandé une seule fois |
| Adresse e-mail | Confirmée par code (`/compte/email/`), envoyé au premier événement ; correction d'une adresse mal saisie ; rappel sur le tableau de bord tant qu'elle n'est pas confirmée |
| Changement de numéro | `/compte/numero/` : l'utilisateur connecté retape son numéro actuel (sans code, 5 erreurs au plus, accès 10 min), puis confirme le nouveau par SMS ; compte et événements suivent ; l'ancien numéro est prévenu |
| Récupération du compte | `/compte/recuperation/`, pour qui a perdu son numéro et sa session : code envoyé à l'e-mail **confirmé** du compte, puis nouveau numéro confirmé par SMS ; même réponse qu'un compte existe ou non ; comptes de l'équipe exclus |
| Espaces séparés | Tableau de bord `/tableau/` pour les organisateurs, photographes et contrôleurs ; les invités n'ont que leur lien personnel |
| Événement | Création guidée avec type, nom, date, heure et lieu obligatoires (date passée refusée), 5 types, cérémonies par défaut selon le type, adresse `/<slug>/`, couleurs, couverture, vocabulaire adapté aux funérailles |
| Page de l'invité | `/i/<jeton>/` : son nom, mot des organisateurs, compte à rebours, ses cérémonies avec lien Google Maps, sa réponse, son carton, les photos. Pas de page publique : `/<slug>/` n'est qu'un aperçu pour l'organisateur (invité fictif), 404 pour les autres ; la photo de couverture n'est servie qu'à l'équipe et aux invités dont le lien est ouvert sur ce téléphone |
| Lien commun | La liste des invités est obligatoire. L'organisateur partage un seul lien `/e/<jeton>/` (bouton WhatsApp du résumé : il choisit ses contacts ou groupes). L'invité y entre son numéro : absent de la liste, refusé ; sur la liste, son carton s'ouvre et se lie à ce téléphone. Dans les formules avec SMS (`sms_reminders`), le numéro est d'abord confirmé par un code SMS (usage `invite`, mêmes limites que les autres codes). Numéros refusés (absent, carton déjà pris) : 20 par heure, par événement et par adresse IP au plus (`JoinFailure`, purgé après 7 jours). Revenir sur le lien commun depuis le même téléphone ouvre directement le carton. Dans les formules avec SMS, le code déplace aussi un carton déjà ouvert ailleurs (navigateur intégré de WhatsApp puis Safari, nouveau téléphone) : la page « déjà ouvert » propose alors « Récupérer mon carton ». Dans les formules avec QR code, ce déplacement crée un nouveau QR code : l'ancien carton ne fait plus entrer personne ; de même pour « Autoriser un autre téléphone » côté organisateur (téléphone perdu ou volé). Codes faux des invités : comptés avec les numéros refusés du lien commun, et à part des codes de connexion (limites par numéro et blocage après 10 codes faux) : s'acharner sur le numéro d'un invité ne bloque jamais la connexion d'un organisateur qui a ce numéro. Numéro de l'étranger tapé sans indicatif : l'erreur rappelle de commencer par + et l'indicatif. « Remplacer le lien commun » : l'ancien ne marche plus, les cartons ouverts restent |
| Invitations | L'organisateur ajoute ses invités (numéro facultatif, mais nécessaire pour le lien commun ; avertissement après un import) ; chaque invité a aussi un lien personnel `/i/<jeton>/` qui sert de clé, sans compte ni code (`events/guest_links.py`). Bouton WhatsApp par invité : conversation de l'invité (ou choix du contact s'il n'a pas de numéro) avec un message prêt, au choix Invitation, Rappel ou Photos (une fois la galerie publiée). Liste : lien ouvert ou non ; export Excel avec les liens |
| Lien lié au téléphone | Le lien est lié au premier téléphone qui l'ouvre : cookie aléatoire `mm_appareil` (400 jours, HttpOnly), seule son empreinte est gardée avec l'invité. La liaison se fait au bouton « Ouvrir mon invitation » (POST), jamais à la simple visite : WhatsApp visite chaque lien pour en faire l'aperçu. Un autre téléphone voit « déjà ouverte sur un autre téléphone » (403). Un même téléphone peut ouvrir plusieurs invitations. L'organisateur connecté ouvre les liens en aperçu sans les lier. Sur la fiche de l'invité : « Autoriser un autre téléphone » (même lien) ou « Remplacer le lien » (nouveau lien et nouveau QR code, les anciens ne valent plus rien) |
| Réponse | Présence, nombre d'accompagnants (obligatoire si l'invité vient), menu ; nom, numéro et cérémonies sont ceux saisis par l'organisateur ; limite d'invités de la formule appliquée sous verrou ; réponses closes pour les invités à partir du jour de la première cérémonie datée (l'organisateur peut toujours modifier un invité) |
| Carton | PNG et PDF générés côté serveur (Pillow), 11 modèles en 4 styles (chic, pagne, festif, sobre), QR code signé sans donnée personnelle |
| Carton personnel | L'organisateur envoie son propre carton (JPG, PNG, WEBP), place le QR code et le nom par glisser-déposer, voit un aperçu ; chaque invité télécharge ce carton avec son QR code et son nom |
| Tableau de bord | Confirmés / en attente / refusés, personnes attendues par cérémonie, export Excel (textes saisis par les invités jamais lus comme des formules), ajout manuel et import d'invités (1 000 lignes par import ; liste plafonnée à deux fois le nombre d'invités de la formule, sans plafond en Prestige) |
| Équipe | Co-organisateur, photographe, contrôleur d'entrée invités par lien à usage unique, droits séparés |
| Contrôle à l'entrée | Page de scan (caméra du navigateur), vert / orange / rouge, liste gardée hors ligne, synchronisation au retour du réseau ; service worker (`/tableau/<slug>/scan/sw.js`) qui garde la page, jsQR, le CSS et les polices sur le téléphone : la page s'ouvre sans réseau une fois visitée en ligne. Un carton lu au même instant par deux contrôleurs n'est accepté qu'une fois. L'heure d'un scan hors ligne vient du téléphone, sauf si elle est impossible (avant la création de l'événement, dans le futur) : l'heure de réception est alors retenue. La liste des invités est effacée du téléphone à la déconnexion, ou dès que l'accès au scan est retiré ; recherche par nom dans la liste gardée hors ligne et « Marquer arrivé » (téléphone déchargé, carton oublié, QR code illisible ou périmé), arrivée enregistrée comme un scan. Cérémonie choisie d'office : celle du jour (la dernière commencée), sinon la prochaine à venir |
| Bibliothèques | HTMX et jsQR hébergés sur le site (`static/vendor/`, sources et empreintes dans `SOURCES.md`) ; plus de CDN dans l'application (la landing charge encore GSAP et Lenis depuis jsDelivr) |
| Galerie | Dépôt par glisser-déposer avec nouvel essai automatique, albums par cérémonie, versions allégées, filigrane optionnel, masquage, suppression définitive (fichiers effacés), publication ; invités prévenus une seule fois : par SMS avec leur lien personnel dans les formules avec rappels SMS (envoyés par la tâche `send_gallery_sms`, pas pendant la publication), sinon par l'organisateur sur WhatsApp (message « Photos ») ; SMS envoyé une seule fois (dépublier puis republier ne renvoie rien et ne prolonge pas la conservation, comptée depuis la première publication), liens signés qui expirent après 6 heures (accès revérifié à chaque fichier : équipe, ou invité confirmé dont le lien est ouvert sur ce téléphone), ZIP pour l'organisateur produit au fil du téléchargement (pas de copie sur disque, noms nettoyés). Versions allégées faites en arrière-plan par le worker (la photo est montrée aux invités dès qu'elle est prête, « Photo en préparation… » pour l'équipe ; photo restée en préparation remise dans la file chaque nuit) ; photo coupée ou abîmée refusée dès l'envoi par une vérification rapide ; JPEG décodés en taille réduite, jusqu'à 210 mégapixels (60 pour les autres formats). Type de chaque fichier reconnu d'après son contenu (JPG, PNG, WEBP, GIF ; MP4, MOV, M4V, WEBM), extension imposée en conséquence, et médias servis avec une politique qui interdit d'exécuter quoi que ce soit |
| Formules | Découverte, Essentiel, Premium, Prestige ; limites appliquées (invités, cérémonies, QR, galerie, vidéo, stockage, adresse personnalisée, mention de la plateforme). La limite d'invités tient même avec des réponses simultanées (verrou sur l'événement) et s'applique aussi aux confirmations faites par l'organisateur. L'interface n'affiche que ce que la formule payée inclut (onglets Galerie et Scan, rôles Photographe et Contrôleur, adresse personnalisée, réglage de la galerie, placement du QR code), et le serveur refuse le reste. Une formule n'est activée qu'au paiement confirmé, et un paiement confirmé en retard pour une formule inférieure ne la fait pas redescendre. Un seul paiement en cours par événement : en commencer un nouveau annule le précédent (et chez l'agrégateur, via `cancel()` du backend). Si l'organisateur paie quand même les deux, l'argent est enregistré et la somme en trop est marquée « à rembourser » : message sur la page Formule, filtre « À rembourser » et action « Marquer comme remboursé » dans l'admin |
| Tâches | `send_gallery_sms` (toutes les 10 minutes : SMS « les photos sont en ligne » aux invités confirmés, une seule fois par invité, publications des 7 derniers jours ; échec réessayé à l'exécution suivante), `send_reminders` (rappel SMS la veille avec le lien personnel, formules avec rappels SMS, invités avec numéro, une seule fois par invité et par cérémonie même si la commande tourne deux fois ; un SMS en échec est réessayé à l'exécution suivante sans bloquer les autres), `purge_expired` (fin de conservation : galerie publiée selon la formule, sinon `EVENT_RETENTION_MONTHS` = 3 mois après la dernière cérémonie, ou `UNDATED_EVENT_RETENTION_MONTHS` = 12 mois après la création sans date ; médias, couverture et image du carton supprimés, invités anonymisés, événement archivé et plus retraité ensuite ; puis codes et adresses IP de plus de 7 jours, comptes inactifs si `ACCOUNT_INACTIVE_MONTHS` > 0) |
| Équipe | Liens d'invitation à usage unique, valables 7 jours, annulables depuis la page Équipe |
| Erreurs et alertes | Pages 400, 403, 404 et 500 en français ; en production, erreurs serveur et alertes de l'app (paiement en double, plafond SMS) envoyées par e-mail aux adresses de `DJANGO_ADMINS` |
| Administration | `/equipe-root/` ; après 5 mots de passe faux depuis une adresse IP, ou 10 sur un même compte, en 15 minutes, les tentatives sont refusées |
| Contrôle de configuration | `manage.py check --deploy` signale les réglages de développement oubliés : SMS ou e-mails non envoyés, paiement factice, proxy, clé secrète, destinataires des alertes ; deux erreurs bloquent le démarrage du conteneur : mode debug actif (`mesmogos.E001`) et clé secrète de développement (`mesmogos.E002`). Le debug n'est actif par défaut qu'en local (SQLite) : avec PostgreSQL il faut `DJANGO_DEBUG=true` (ce que fait la CI) |

Sécurité : chaque vue passe par `events/permissions.py::get_event_for_role`, qui
renvoie 404 dès qu'un utilisateur n'a pas de rôle sur l'événement (règle n° 1).
Les tests `tests/test_events.py::IsolationTests` le vérifient.

Support : un utilisateur sans e-mail confirmé qui a perdu son numéro passe par
l'équipe, qui change le numéro dans l'admin (`/equipe-root/`) après avoir vérifié
son identité.

## Plusieurs clients en même temps

| Sujet | Fonctionnement |
|---|---|
| File de tâches | Le travail lent ne se fait pas pendant les pages : versions réduites des photos (`gallery/tasks.py`) et envoi des codes SMS (`accounts/tasks.py`) passent par une file gardée dans PostgreSQL (`django-tasks-db`), traitée par le service `worker` (`manage.py db_worker`, plusieurs possibles : `docker compose up -d --scale worker=3`). En local et dans les tests, les tâches s'exécutent aussitôt (`TASKS_BACKEND`). Tâches terminées effacées après 7 jours par `purge_expired` |
| Fichiers | Django vérifie l'accès à chaque photo, vidéo ou couverture, puis nginx envoie le fichier (`X-Accel-Redirect`, `MEDIA_ACCEL_PREFIX`, `config/files.py`) : un téléchargement long n'occupe pas Django, et les vidéos se lisent par morceaux (iPhone). Avec un stockage S3 (`S3_BUCKET`), redirection vers un lien signé de 5 minutes |
| Capacité | `WEB_WORKERS` × `WEB_THREADS` requêtes traitées en même temps (12 par défaut, `config/gunicorn.conf.py`), réglable dans `.env` ; chaque processus redémarre régulièrement (mémoire stable) |
| Page de santé | `/sante/` : « ok » si la base répond, sinon 503 ; utilisée par docker et à brancher sur une alerte de disponibilité |
| Sauvegardes | Service `backup` : copie compressée de la base chaque jour dans `./sauvegardes`, gardée 14 jours (`deploy/backup.sh`, restauration décrite dans le fichier). **À copier hors du serveur** |
| Erreurs | Sentry ou compatible si `SENTRY_DSN` est défini, sans adresse IP, cookies ni contenu des formulaires |
| Test de charge | `loadtest/locustfile.py` (Locust, `requirements-dev.txt`) : visiteurs, invités et organisateurs en même temps ; `manage.py loadtest_session <slug>` donne les valeurs à utiliser. Uniquement sur un serveur de test |

## Tests

```
python manage.py test tests --parallel 4
```

En local, les tests tournent sur SQLite. Sur GitHub, le workflow
`.github/workflows/tests.yml` les relance à chaque envoi sur `main` et à chaque
pull request, sur PostgreSQL comme en production (verrous et longueurs
maximales réellement appliqués).

## Ce qu'il reste à brancher avant la production

1. **SMS / WhatsApp** : écrire le backend du fournisseur dans `accounts/sms.py`.
2. **E-mails** : choisir un fournisseur SMTP et renseigner les variables `EMAIL_*`
   (voir `.env.example`). Sans cela, les codes de confirmation et de récupération
   ne partent pas.
3. **Paiement** : backend CinetPay, PayDunya ou Hub2 dans `events/payments.py`
   (le backend `fake` est refusé quand `DEBUG=false`). Vérifier chaque webhook
   auprès de l'API de l'agrégateur, et annuler dans `cancel()` une transaction
   remplacée par un nouveau paiement. Les trop-perçus se remboursent chez
   l'agrégateur, puis se marquent « remboursé » dans l'admin.
4. **Stockage des médias** : choisir un service compatible S3 et renseigner
   `S3_*` (déjà géré par `django-storages`) ; nécessaire avant un deuxième serveur.
5. **Sauvegardes hors du serveur** : copier `./sauvegardes` ailleurs chaque jour
   (stockage S3, autre serveur) et tester une restauration.
6. **Surveillance** : créer un compte Sentry (ou compatible) et renseigner
   `SENTRY_DSN` ; brancher une alerte de disponibilité sur `/sante/`.
7. **Test de charge** sur un serveur de test identique à la production, avant le
   lancement (`loadtest/locustfile.py`).
8. **Avant chaque mise en ligne** : `manage.py check --deploy` ne doit plus afficher
   d'alerte `mesmogos.W00x`.
9. **Hébergement** : sur un VPS avec Docker, copier `.env.example` en `.env`, le
   remplir, puis `docker compose up -d --build` (PostgreSQL, gunicorn, worker, sauvegardes, nginx ;
   `Dockerfile`, `docker-compose.yml`, `deploy/`). Au démarrage, le conteneur
   applique `migrate`, `collectstatic` et `check --deploy`. Dépendances du
   serveur : `requirements-prod.txt`. Reste à brancher le certificat HTTPS et
   les tâches planifiées (`send_reminders` chaque jour, `send_gallery_sms` toutes
   les 10 minutes, `purge_expired` chaque nuit : `docker compose exec web python manage.py …` depuis cron).
   Ajuster les limites d'envoi (`OTP_MAX_PER_IP_*`, `SMS_CODES_DAILY_MAX`, `GUEST_SMS_CODES_DAILY_MAX`) selon le
   trafic réel et le budget SMS.
10. Polices du carton : déposer les fichiers `.ttf` (ex. Playfair Display, Inter)
   dans `static/fonts/`.
11. Faire valider les textes légaux (`templates/legal.html`, qui décrit le
   fonctionnement réel du site), renseigner `CONTACT_EMAIL`, faire la déclaration
   ARTCI, et fixer la durée de
   conservation des comptes inactifs (`ACCOUNT_INACTIVE_MONTHS`, désactivée par défaut).

## Arborescence

```
accounts/   utilisateur par téléphone, codes, changement de numéro,
            confirmation de l'e-mail (email_check.py), récupération (recovery.py),
            limites (limits.py), appareils (devices.py), suppression (deletion.py),
            alertes de configuration (checks.py)
events/     événements, cérémonies, invités, cartons, scan, formules, paiement
gallery/    albums, médias, dépôt, consultation
templates/  pages HTML
static/     CSS, scripts du scan et du dépôt, bibliothèques (vendor/)
tests/      tests automatiques
```
