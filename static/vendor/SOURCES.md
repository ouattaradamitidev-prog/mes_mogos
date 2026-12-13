# Bibliothèques tierces hébergées sur le site

Servies depuis `static/vendor/` plutôt que depuis un CDN : le site ne dépend
plus d'un service extérieur, et la page de scan peut s'ouvrir sans réseau.

| Fichier | Bibliothèque | Source | Licence | SHA-256 |
|---|---|---|---|---|
| `htmx-2.0.4.min.js` | htmx 2.0.4 | https://unpkg.com/htmx.org@2.0.4/dist/htmx.min.js | BSD Zero Clause (0BSD) | `e209dda5c8235479f3166defc7750e1dbcd5a5c1808b7792fc2e6733768fb447` |
| `jsqr-1.4.0.js` | jsQR 1.4.0 | https://unpkg.com/jsqr@1.4.0/dist/jsQR.js | Apache 2.0 | `bc40c8a15196236b2314db0856f72ca0b49980cd5413b8c852a7349f5fee0859` |

Pour mettre à jour : télécharger la nouvelle version, changer le numéro dans le
nom du fichier (les navigateurs et le service worker du scan gardent l'ancien
en cache sinon), mettre à jour les références dans `templates/base.html`,
`static/js/scan.js` et `static/js/scan-sw.js`, puis ce tableau.
