# Interface web — GPF Extraction

Interface web **expérimentale et non officielle** pour le service d'extraction de la
Géoplateforme : l'essentiel de ce que fait le plugin QGIS, sans rien à installer.

Publiée par GitHub Pages : <https://ignf-xavier.github.io/qgis_gpf_extraction/>, avec sa documentation
et son tutoriel (web et plugin) : `aide.html`, captures dans `aide/`.

## Ce qu'elle fait

- **Emprise** : recherche administrative (commune, département, région — API de géocodage de la
  Géoplateforme, contour précis), préréglages (France métropolitaine, chacun des 5 DOM avec son
  vrai contour), rectangle dessiné ou saisi, **fichier GeoJSON** de polygones (lu dans le navigateur,
  reprojeté s'il déclare une autre projection), le tout visualisé sur le Plan IGN (carte OpenLayers avec les
  extensions Géoplateforme : changement de couche, recherche d'adresse, coordonnées du curseur).
- **Étapes repliables** : connexion, emprise, produit, paramètres, requête et jobs sont des accordéons DSFR
  avec un badge d'état ; « Continuer » ouvre l'étape suivante et les étapes sans objet sont désactivées.
- **Produit et tables** : liste des produits du compte, sélecteur de tables (classées par thème pour la BD TOPO®,
  même classement que le plugin, une table inconnue rangée dans « Autres »), prédicats géométriques
  multiples combinés en OU, projection de sortie (affichée avec son nom, ex. « EPSG:2154 — RGF93 v1 /
  Lambert-93 »), format, fusion en un seul fichier, durée de rétention.
- **Colonnes et filtre par table** : colonnes exportées au choix (toutes par défaut, géométrie toujours
  gardée) et conditions « attribut, opérateur, valeur » combinées en ET ou en OU, regroupables (un groupe a
  sa propre combinaison), le tout en ET avec le filtre géographique ; le SQL envoyé est affiché ; une condition invalide bloque le lancement avec son motif. Même règle que le plugin
  (`web/js/attribute-filter.js` et `gpf_extraction/core/attribute_filter.py`, testés sur les mêmes cas).
- **Requête** : le corps JSON est affiché (modifiable en mode avancé), copiable en JSON ou en `curl`.
  Le filtre spatial utilise le contour, exprimé dans la projection *native* de la donnée
  (indépendante de la projection de sortie choisie). Le contour est recopié dans le filtre de chaque
  table : un contour très détaillé (Guadeloupe : ~103 000 sommets, requête de 6,8 Mo) fait refuser la
  requête (HTTP 500). Le choix « Contour envoyé au serveur » est donc **automatique** par défaut :
  contour précis s'il tient dans le budget, sinon simplifié (10 à 250 m), sinon rectangles englobants,
  sinon bbox ; le résumé de la requête indique ce qui part réellement. Le contour simplifié est élargi
  de sa tolérance (JSTS : simplification puis buffer, partie par partie), comme dans le plugin : rien
  n'est rogné au bord, on récupère au plus un peu de données en plus ; les modes « précis » et
  « rectangles » restent au choix.
  Le service refuse toute requête de plus de ≈ 256 Ko (mesuré entre 256 500 et 262 000 octets pour tout le
  corps) : le budget est de 200 Ko, et la tolérance est choisie d'après la **taille encodée** du filtre.
  Le contour part en **TWKB hexadécimal** (`ST_GeomFromTWKB`), ≈ 4,6 fois plus léger que le WKT.
  `Contains`, `Within`, `Touches`, `Crosses`, `Overlaps` et `Equals` impliquent `Intersects` : cochés avec lui,
  ils ne sont pas envoyés (même résultat, une copie du contour en moins ; la page l'indique).
  Quand une seule requête dégraderait le contour mais que quelques lots de tables le garderaient fidèle, une
  case propose de **découper en plusieurs extractions** lancées l'une après l'autre (un seul job à la fois côté
  service) : la page lance elle-même le lot suivant, elle doit donc rester ouverte jusqu'au dernier.
- **Jobs** : lancement, suivi paginé (5 par page), annulation, journal d'un job en échec, téléchargement des fichiers (demandés au service
  avec le jeton, qu'il exige ; écrits au fil de l'eau quand le navigateur le permet, sinon préparés en mémoire),
  avertissements sur les résultats suspects. Une liste des **jobs du serveur** (du plus récent
  au plus ancien, filtre par statut, 5 par page) se pagine sans recharger la page : le service ne donne ni
  total ni tri, la liste complète est donc chargée une fois puis découpée dans le navigateur.
- **Fin de job** : titre de l'onglet préfixé (« ✓ Terminé ») et notification du navigateur si elle a été
  autorisée au lancement.
- Les erreurs du service s'affichent avec la requête envoyée et la réponse reçue, copiables, et une piste
  selon le code HTTP (mêmes conseils que le plugin).

## Ce qu'elle ne fait pas (par rapport au plugin QGIS)

- Pas de découpage des couches à l'emprise, de renommage du GeoPackage, ni d'application automatique
  de styles : ce sont des opérations côté QGIS, après téléchargement.
- Pas d'expression QGIS, de couche de polygones du projet (un fichier GeoJSON la remplace), de relance d'un
  job, d'algorithme de traitement ni d'interface en anglais.
- Un seul produit par extraction : un job ne porte que sur un produit et le service refuse un second job
  tant que le premier tourne (HTTP 429, pas de file d'attente côté serveur).
- Pas de connexion automatique : voir ci-dessous.

## Connexion

Le service d'extraction exige un jeton OAuth2. Une page statique ne peut pas s'authentifier avec les
clients existants : le client public du Swagger refuse toute redirection vers une autre origine (HTTP 400)
et le flux « device » y est désactivé. L'interface accepte donc **un jeton Bearer collé à la main**
(temporaire, conservé en mémoire — ou en `sessionStorage` si on le demande, jamais en `localStorage` —
et envoyé uniquement à `data.geopf.fr`).

Le code d'une connexion OAuth2 *Authorization Code + PKCE* est déjà présent mais **inactif** : il
suffira de renseigner `OIDC.clientId` dans `js/config.js` une fois qu'un client dédié aura été
enregistré côté Géoplateforme avec l'URL de cette page comme URI de redirection.

Sans jeton, la recherche d'emprise, la carte et la construction de la requête fonctionnent déjà
(services publics) ; seuls la liste des produits et le lancement exigent d'être connecté.

## Technologies et licences

- **Mise en forme** : [système de design de l'État (DSFR)](https://www.systeme-de-design.gouv.fr/) 1.14.4,
  hébergé par le site lui-même (aucun CDN). Thème clair/sombre via « Paramètres d'affichage ».
- **Carte** : [OpenLayers](https://openlayers.org/) et
  [`geopf-extensions-openlayers`](https://github.com/IGNF/geopf-extensions-openlayers) (thème DSFR) :
  couches Plan IGN, photographies aériennes et limites administratives, sélecteur de couches,
  recherche, zoom, position de la souris. Au chargement, la configuration Géoplateforme (lot
  `essentiels`) est lue sur `raw.githubusercontent.com` ; si elle est indisponible, la carte affiche un
  message et le reste de la page continue de fonctionner.
- **À savoir** : le DSFR et la fonte Marianne sont réservés aux sites des services publics (voir leurs
  [conditions d'utilisation](https://github.com/GouvernementFR/dsfr/blob/main/doc/legal/cgu.md)) ; cette
  interface est **non officielle** et n'en reprend donc pas le bloc-marque (Marianne, « République
  Française »). `geopf-extensions-openlayers` est publiée sous licence AGPL-3.0 : le site publié l'embarque.

## Développement

Le site est construit avec [esbuild](https://esbuild.github.io/) (`build.mjs`) : `js/app.js`, OpenLayers et
les extensions Géoplateforme sont regroupés dans `dist/app.js` et `dist/app.css`, et le DSFR est copié depuis
`node_modules`. Les versions sont figées par `package-lock.json`.

```bash
cd web
npm ci                      # dépendances
npm test                    # tests unitaires (modèles, géométrie, requête, auth, API)
npm run build               # construit dist/
npx http-server dist -p 8080   # ou tout serveur statique, puis http://localhost:8080
```

Le déploiement est assuré par `.github/workflows/web-pages.yml` : les tests tournent à chaque
modification de `web/`, puis `npm run build` produit `web/dist`, seul dossier publié.
