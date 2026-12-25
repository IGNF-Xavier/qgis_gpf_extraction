# GPF Extraction

> ⚠️ **Plugin expérimental — ne pas utiliser en production.**
> Fork de l'ancien plugin *BD TOPO® Extractor* de Jules Grillot, réécrit
> autour du nouveau service d'extraction authentifié de la Géoplateforme
> et renommé **GPF Extraction**. Testé en conditions réelles (processus
> BD TOPO et GPU_EXTRACTION), mais n'est pas passé par un vrai processus
> de publication — attendez-vous à des aspérités, et signalez tout
> comportement inattendu.

[English documentation](README.md)

## Description

### Pourquoi ?

Cet outil permet d'extraire la BD TOPO® et les autres produits de la
Géoplateforme auxquels votre compte a accès, via son nouveau
service d'extraction (une API OGC API - Processes, extraction asynchrone
par job) plutôt que l'ancien WFS anonyme.

L'interface est en français ; elle passe en anglais quand QGIS est réglé sur une autre langue.

### Comment l'utiliser

![Fenêtre du plugin](resources/images/plugin_ui_fr.png)

[Démonstration en vidéo, sous-titrée](https://ignf-xavier.github.io/qgis_gpf_extraction/aide.html#video) (1 min 20).

1. **Se connecter** à la Géoplateforme : réutilisez une configuration
   d'authentification QGIS existante — par exemple celle créée par le
   [plugin officiel QGIS Géoplateforme](https://github.com/Geoplateforme/plugin-qgis-geoplateforme).
   (Le bouton « Se connecter » autonome intégré est actuellement
   désactivé — voir *Limitations connues*.)
2. **Choisir une emprise** : un rectangle (carte affichée, emprise d'une couche,
   dessin ou saisie), une commune, un
   département ou une région recherchés par nom (les homonymes sont
   désambiguïsés par le code département/région), un préréglage (France
   métropolitaine — un rectangle englobant, aucune entité « pays » n'existe
   — ou l'un des DOM avec son vrai contour — Guadeloupe, Martinique, Guyane,
   La Réunion, Mayotte — affichés dès que le champ de recherche est vide),
   ou une couche de polygones du projet (toutes ses entités, ou seulement celles
   sélectionnées — plusieurs entités sont fusionnées en une seule emprise).
   Choisir une commune, un département, une région ou un préréglage zoome la
   carte dessus en arrière-plan (repère visuel immédiat, notamment utile pour
   les homonymes) — sauté silencieusement si la projection du canevas n'est
   pas définie pour cette zone (ex. Lambert-93 pour un DOM). Le libellé
   d'emprise affiché reste un simple rectangle englobant même dans ce cas :
   le filtre envoyé au serveur utilise le contour, simplifié ou remplacé par
   des rectangles englobants quand il est trop lourd (liste « Contour envoyé
   au serveur » : automatique par défaut ; un contour de plusieurs centaines
   de milliers de sommets, comme la Guadeloupe, faisait refuser la requête
   avec une erreur HTTP 500).
   En choisissant un DOM, un avertissement s'affiche si le titre du produit
   sélectionné indique explicitement ne pas couvrir les DOM (ex. « France
   entière (hors DOM) ») — une heuristique basée sur une convention de
   nommage, pas une vérification réelle de disponibilité (aucune API ne
   l'expose), et donc muette si le titre ne dit rien dans un sens ou
   l'autre. Choisissez le(s) prédicat(s) géométrique(s) à appliquer
   (`Intersects`, `Contains`, `Within`, `Disjoint`, `Touches`, `Crosses`,
   `Overlaps`, `Equals` — plusieurs peuvent être cochés en même temps,
   combinés en OU), et optionnellement découpez les entités téléchargées
   à la géométrie exacte de l'emprise (plutôt que d'obtenir la géométrie
   entière de chaque entité qui la croise) — fait côté client après
   téléchargement, le service d'extraction n'ayant aucun moyen de
   découper les géométries côté serveur (vérifié en conditions réelles :
   une expression `ST_Intersection` dans l'entrée `attributes` est
   rejetée par l'API).
3. **Choisir un produit** parmi les processus auxquels votre compte a
   accès (la BD TOPO® apparaît en premier dans la liste quand elle est
   disponible).
4. **Renseigner les paramètres**. Pour les processus d'extraction
   « ARCHIVE depuis VECTOR-DB » (BD TOPO, GPU_EXTRACTION, ...), un
   sélecteur de tables dédié permet de cocher les tables voulues et
   génère automatiquement le filtre spatial de chacune à partir de
   l'emprise et du/des prédicat(s) choisis. La projection de sortie
   (`srs`) est une liste déroulante pré-remplie avec la projection native
   de la donnée stockée puis quelques projections courantes, éditable
   pour tout autre code `EPSG:xxxx` — indépendante du filtre lui-même,
   toujours évalué dans la projection propre de la donnée source, quelle
   que soit la projection de sortie choisie. Un éditeur JSON brut avancé
   reste toujours disponible en secours pour ce que le formulaire
   générique ne couvre pas. Pour la BD TOPO®, les tables sont classées par
   thème, et « Colonnes et filtre... » limite, table par table, les colonnes
   exportées et les objets demandés (conditions en ET ou en OU, ou expression
   QGIS).
5. **Lancer l'extraction**. Cela **ne bloque pas QGIS** : le job tourne
   sur le serveur (généralement plusieurs minutes) et est suivi en
   arrière-plan. Vous pouvez continuer à travailler, fermer la fenêtre de
   progression, ou même fermer QGIS entièrement — voir ci-dessous.
6. Une fois téléchargé, les tables sans aucune entité dans l'emprise
   demandée sont retirées du GeoPackage, un petit rapport de génération
   (tables demandées vs couches livrées, couches vides retirées, éventuels
   échecs de téléchargement) est affiché et journalisé dans le panneau de
   messages QGIS, puis le résultat — renommé d'après ce que vous avez
   saisi dans « Nom du GeoPackage », le cas échéant (un fichier par table
   reçoit le nom de la table en suffixe) — est ajouté à votre projet. Un
   fichier déjà présent n'est jamais remplacé : le nouveau est numéroté.
   Le résultat est
   découpé à l'emprise avant cet ajout si demandé (les couches découpées sont
   alors enregistrées dans un fichier `…_decoupe.gpkg` ; le fichier
   téléchargé garde les géométries entières). Un éventuel style publié pour ce
   produit dans le catalogue de métadonnées (CSW) de la Géoplateforme est
   recherché et appliqué automatiquement par table — si plusieurs styles
   correspondent à une même table, on vous demande lequel utiliser. Le style est
   appliqué à toutes les échelles, les valeurs qu'il ne prévoit pas sont
   dessinées en gris et les images manquantes remplacées par un point. *(Voir
   Limitations connues : cette recherche de style peut prendre environ 35
   secondes la première fois dans une session QGIS.)*

La fenêtre lance et récupère les extractions par des traitements, disponibles
aussi dans la Boîte à outils, dans un modèle ou en traitement par lot, avec le
compte connecté dans le plugin :

| Traitement | Ce qu'il fait |
|---|---|
| `gpf_extraction:extract` | lance, attend, télécharge et charge |
| `gpf_extraction:submit` | lance le job et rend la main aussitôt |
| `gpf_extraction:retrieve` | attend si besoin, télécharge, découpe et charge le résultat d'un job |
| `gpf_extraction:adminboundary` | couche de polygones d'une commune, d'un département ou d'une région, par son nom |

Colonnes, filtres (expressions QGIS), relation spatiale, découpage et lots sont
aussi des paramètres. Le produit se désigne par une partie de son nom (ex.
`BDTOPO_FRA`, le millésime le plus récent est retenu). Un [modèle prêt à l'emploi](https://ignf-xavier.github.io/qgis_gpf_extraction/aide.html#qgis-modele) (`.model3`) extrait autour
d'une zone, avec un tampon en mètres.

### Contour envoyé, prédicats et extraction découpée

Le service d'extraction n'a **pas d'entrée d'emprise commune** : le contour est recopié dans le filtre de
**chaque table**, et il refuse toute requête dépassant environ **256 Ko** (HTTP 500 à la création, mesuré entre
256 500 et 262 000 octets pour l'ensemble du corps). Un contour de département détaillé en pèse plusieurs
centaines. Le plugin le réduit donc avant l'envoi, et dit dans le dialogue ce qui part réellement :

- **Contour envoyé au serveur** (liste dans le groupe « Emprise ») : *automatique* (par défaut) — contour précis
  s'il tient dans le budget (200 Ko pour toute la requête), sinon simplifié (de 10 à 250 m) **puis élargi de
  la même tolérance**, de sorte que l'emprise reste couverte ; sinon rectangles englobants, sinon bbox. La
  tolérance est choisie d'après la **taille encodée** du filtre. On peut forcer *contour précis*, *rectangles*
  ou *rectangle unique*.
- **Encodage compact** : le contour est envoyé en TWKB hexadécimal (`ST_GeomFromTWKB`), environ 4,6 fois plus
  léger que le WKT, ce qui permet de garder un contour plus fin à poids égal.
- **Prédicats** : `Contains`, `Within`, `Touches`, `Crosses`, `Overlaps` et `Equals` impliquent tous
  `Intersects` ; cocher `Intersects` avec l'un d'eux donne exactement les mêmes lignes que `Intersects` seul.
  Le plugin n'envoie alors que `Intersects` (et le dit). `Disjoint`, contraire d'`Intersects`, est conservé.
- **Découper en plusieurs extractions** : quand une seule requête dégraderait le contour (simplification au-delà
  de 50 m, rectangles ou bbox) mais que quelques lots de tables le garderaient fidèle, une case propose de
  répartir les tables en N extractions lancées **l'une après l'autre** (le service n'accepte qu'un job à la
  fois). Chaque lot a son sous-dossier `lotN` et son GeoPackage. Fermer QGIS entre deux lots est possible : la
  fenêtre « Jobs en cours » propose de **reprendre les lots restants**. Annuler un lot abandonne les suivants.

### Suivre les jobs — « Jobs en cours »

Un job continue de tourner sur le serveur de la Géoplateforme
indépendamment de QGIS. L'entrée **« Jobs en cours »** du menu du plugin
liste tous les jobs lancés depuis cette installation, les plus récents en
tête — leur statut (en
cours / prêt à télécharger / téléchargé, avec son dossier de destination),
un commentaire optionnel que vous pouvez renseigner au lancement pour les
distinguer, et des actions pour rafraîchir leur statut, télécharger leur
résultat, ouvrir leur dossier, ou les oublier. « Journal... » affiche le
journal d'un job en échec ; « Relancer... » renvoie la même demande, sous le
nom de votre choix, et la colonne « Relance » relie les deux jobs.

Fermer QGIS ne fait rien perdre : le job continue sur le serveur et reste
listé à la prochaine ouverture. Une confirmation n'est demandée que si un
téléchargement de résultat est en cours à ce moment-là (il serait interrompu). Si un job n'apparaît pas dans la
liste (ex. lancé avant une mise à jour du plugin, ou depuis une autre
installation), utilisez **« Importer les jobs du serveur »** dans ce même
dialogue pour le retrouver depuis la Géoplateforme. Les jobs que vous avez
oubliés ou annulés ne sont pas réimportés.

## Limitations connues (statut expérimental)

- Le corps de requête exact attendu par chaque processus est déduit à
  l'exécution de ce que renvoie l'API (`GET /processes/{id}`), car il
  n'est pas entièrement typé dans la description OpenAPI du service. Il a
  été validé en conditions réelles sur les processus « BD TOPO » et
  « GPU_EXTRACTION » ; d'autres processus pourraient nécessiter des
  ajustements via l'éditeur JSON avancé.
- Le bouton de connexion autonome « Se connecter » est désactivé : le
  client OAuth2 public utilisé par le Swagger officiel (`gpf-swagger`)
  n'accepte pas de redirection locale (callback). Un client OAuth2 dédié,
  enregistré auprès de la Géoplateforme, serait nécessaire pour le
  réactiver. En attendant, réutilisez une configuration d'authentification
  existante (par exemple celle du plugin officiel QGIS Géoplateforme).
- L'application automatique de style ne fonctionne que pour les produits
  réellement référencés avec une ressource de style dans le catalogue de
  métadonnées de la Géoplateforme (la BD TOPO en a un ; ce n'est pas le
  cas de tous les produits — GPU_EXTRACTION, actuellement, n'en a pas).
  Quand aucun n'est trouvé, le résultat est chargé avec le rendu par
  défaut de QGIS.
- Si le serveur renvoie le résultat sous forme d'archive compressée
  (paramètre `compression` explicitement mis à `7zip`), le plugin ne la
  décompresse pas — 7-Zip (ou équivalent) est nécessaire. Laisser
  `compression` non renseigné évite complètement ce cas.
- **Erreurs du service** : quand le service refuse une requête, une fenêtre
  affiche la requête envoyée et la réponse reçue (texte sélectionnable,
  bouton « Copier »), pour la rejouer ou la signaler telle quelle.
  Historique : le 2026-09-01, avec « Fusionner toutes les tables en un seul
  fichier » activé, le service renvoyait `HTTP 500` dès 59 tables (BD TOPO®
  tous thèmes) alors que 58 passaient, quelle que soit la table exclue ; ce
  comportement n'a plus été reproduit le 2026-09-25 (59 tables fusionnées
  acceptées). Le plugin n'empêche rien en amont ; en cas de 500 avec la
  fusion activée, un message ajoute cette piste au message d'erreur.
- **Résultats vides** : un job peut être déclaré réussi par le service en ne
  livrant qu'un GeoPackage sans aucune couche (observé une fois, sur une
  extraction de 10 tables à l'échelle de la France, non reproduit). Le plugin
  affiche alors un avertissement.
- **Recherche administrative** : interroge désormais l'API de géocodage de
  la Géoplateforme (`index=poi&category=administratif`,
  `returntruegeometry=true`) plutôt que `geo.api.gouv.fr`, utilisée jusqu'en
  3.4.3 (elle a cessé de renvoyer le contour des départements et des régions
  — seules les communes fonctionnaient encore) ou le WFS ADMIN EXPRESS brut
  utilisé brièvement en 3.4.4 (trois requêtes séparées, une par niveau, à
  trier soi-même) : l'API de géocodage cherche les trois niveaux en une
  seule requête, avec sa propre pertinence, et peut renvoyer le contour réel
  sur demande plutôt qu'un simple point. La France métropolitaine reste un
  rectangle englobant (aucune entité « pays » n'existe) ; les DOM en
  préréglage gardent leur vrai contour, obtenu directement par code INSEE
  via le WFS (aucune ambiguïté à lever là, pas besoin de la pertinence de
  l'API de géocodage).
### ⚠️ La découverte de styles via le catalogue CSW est un contournement, pas une solution

**La disponibilité d'un style (SLD) pour un produit n'est pas exposée par
le service d'extraction lui-même.** Le plugin la déduit en interrogeant le
catalogue général de métadonnées (CSW) de la Géoplateforme : il télécharge
la liste de l'ensemble des fiches du catalogue pour y retrouver, par
correspondance de titre, celle du produit extrait, puis y cherche une
ressource en ligne ressemblant à un style, puis fait correspondre chaque
fichier `.sld` du paquet trouvé à une table par une heuristique de
correspondance de nom (préfixe de produit, articles français tolérés).
Constats faits en conditions réelles sur la BD TOPO® (produit le mieux
couvert des deux testés) :

- **34 des 59 tables** du produit « BD TOPO® tous thèmes » n'ont **aucun**
  style publié dans le paquet IGN correspondant (25 en ont un) — une
  absence réelle côté IGN, vérifiée une par une, pas un défaut de
  correspondance du plugin.
- **Des styles qui cachent des objets** : toutes les règles sont limitées à
  une plage d'échelles, aucune ne prévoit les valeurs non listées, des images
  citées manquent dans le paquet, et deux fichiers ne définissent que des
  étiquettes (le symbole par défaut de QGIS est alors gardé). Le plugin
  complète les styles après les avoir appliqués.
- **11 des 36 fichiers SLD** de ce même paquet ne correspondent à **aucune**
  des 59 tables (styles orphelins — catégories ou tables absentes de ce
  produit précis).
- **Au moins 4 incohérences de nommage distinctes** rencontrées entre
  fichiers SLD et tables (une faute de frappe IGN, deux absences
  d'article français d'un côté ou de l'autre, et un vrai faux positif —
  le style d'une piste d'atterrissage s'attribuait à tort à la table de
  l'aérodrome entier) ont dû être corrigées une à une côté client, au prix
  d'une heuristique de correspondance non triviale — sans garantie
  qu'elle couvre tous les cas pour ce produit, ni pour d'autres.
- **Le catalogue CSW n'est pas prévu pour ce type de recherche** : la
  recherche plein texte côté serveur (`GetRecords` avec une contrainte
  CQL/OGC Filter) échoue systématiquement (erreur serveur), ce qui oblige
  à récupérer l'intégralité du catalogue (plusieurs centaines de fiches)
  pour filtrer côté client — mesuré à environ 30 secondes. Ce coût est
  désormais masqué par un préchargement en arrière-plan à l'ouverture du
  dialogue d'extraction (pendant que l'utilisateur configure le reste),
  mais reste entièrement dû à l'absence d'un moyen de recherche adapté.

**Un service dédié, associé au service d'extraction, qui indiquerait
directement — pour un produit ou une donnée stockée donnée — si un ou
plusieurs styles SLD existent et où les récupérer, simplifierait et
fiabiliserait considérablement cette fonctionnalité,** à la place de ce
contournement heuristique et coûteux via un catalogue de métadonnées
généraliste qui n'a pas été conçu pour cet usage.

Voir aussi le [CHANGELOG](../CHANGELOG.md) pour l'historique détaillé des
versions.

## Références

- Documentation et tutoriel du plugin : <https://ignf-xavier.github.io/qgis_gpf_extraction/aide.html>
- Swagger du service d'extraction : <https://data.geopf.fr/extraction/swagger-ui/index.html>
