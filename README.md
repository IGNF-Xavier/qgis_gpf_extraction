
# GPF Extraction - QGIS Plugin

> ⚠️ **Plugin expérimental — ne pas utiliser en production.**
> Fork réécrit de l'ancien plugin *BD TOPO® Extractor*, renommé **GPF
> Extraction**. Fonctionnel et testé en conditions réelles sur plusieurs
> produits, mais pas passé par un vrai processus de publication (pas de
> revue de code externe, pas de suite de tests automatisés complète) :
> attendez-vous à des aspérités, et signalez tout comportement inattendu
> via une [issue](https://github.com/IGNF-Xavier/qgis_gpf_extraction/issues).

**Documentation et tutoriel : <https://ignf-xavier.github.io/qgis_gpf_extraction/aide.html>**

## À quoi sert ce plugin

Il permet d'extraire la BD TOPO® et tout autre produit de la Géoplateforme
auquel votre compte Géoplateforme a accès, via son
service d'extraction authentifié (une API OGC API - Processes, extraction
asynchrone par job côté serveur) — plutôt que l'ancien flux WFS anonyme et
non authentifié de l'ancien plugin.

Une [démonstration en vidéo, sous-titrée](https://ignf-xavier.github.io/qgis_gpf_extraction/aide.html#video),
ouvre la page d'aide.

## Périmètre fonctionnel actuel

- **Langue** : le plugin est en français ; il passe en anglais quand QGIS est
  réglé sur une autre langue.
- **Connexion** à la Géoplateforme via une configuration d'authentification
  QGIS existante (OAuth2). (celle du plugin Geoplateforme pour QGIS fonctionne)
- **Choix de l'emprise** : rectangle avec le composant d'emprise de QGIS
  (carte affichée, emprise d'une couche, dessin ou saisie), emprise
  administrative (commune, département, région, recherchée par nom), ou une
  couche de polygones du projet (toutes ses entités, ou seulement celles
  sélectionnées : l'emprise suit alors la sélection faite dans QGIS, la
  fenêtre pouvant rester ouverte). L'emprise réellement envoyée au serveur
  (contour précis, simplifié, rectangles ou rectangle unique) peut être
  affichée sur la carte.
- **Choix du produit** parmi les processus d'extraction auxquels le compte
  connecté a accès.
- **Sélecteur de tables** (pour les processus « ARCHIVE depuis
  VECTOR-DB », type BD TOPO) avec filtre spatial automatique par table,
  combinant un ou plusieurs prédicats géométriques au choix (`Intersects`,
  `Contains`, `Within`, `Disjoint`, `Touches`, `Crosses`, `Overlaps`,
  `Equals`). Pour la BD TOPO®, les tables sont **classées par thème**
  (Administratif, Bâti, Transport... comme dans la documentation IGN), la
  case d'un thème cochant toutes ses tables ; une table nouvelle, inconnue
  du classement (`gpf_extraction/resources/table_themes.json`), est rangée
  dans « Autres ».
- **Colonnes et filtre par table** : choix des colonnes exportées (toutes
  par défaut, la géométrie toujours gardée) et filtre sur les valeurs sans
  écrire de SQL (attribut, opérateur, valeur : égal, différent, inférieur,
  supérieur, contient, commence par, liste, vide). Les conditions sont
  combinées en ET ou en OU et regroupables (par exemple « (hauteur > 10 ou
  nature = Église) et état = En service ») ; le filtre s'ajoute en ET au
  filtre géographique. Pour aller plus loin, une **expression QGIS** (saisie
  ou constructeur d'expressions de QGIS) est traduite en SQL pour le
  service ; ce qu'il ne sait pas exécuter est refusé avant le lancement.
- **Projection de sortie** au choix (projections courantes affichées avec
  leur nom, projection du projet, éditable pour tout code EPSG), **nom du GeoPackage** personnalisable, et
  **découpage optionnel** des entités téléchargées à l'emprise exacte.
- **Suivi des jobs** non bloquant et persistant entre sessions QGIS
  (menu « Jobs en cours ») : un job continue de tourner côté serveur même
  si QGIS est fermé, et reste retrouvable ensuite. La fin d'un job est
  signalée dans la barre de messages de QGIS et dans la barre des tâches.
  Un job peut être **relancé** avec la même demande, sous un autre nom si
  on veut, et le **journal** d'un job en échec peut être lu et copié.
- **Résumé** de l'extraction au-dessus du bouton OK (emprise, produit,
  tables, format, projection, dossier).
- **Traitements** dans la boîte à outils, pour les modèles, le traitement par
  lot ou la console, avec le compte connecté dans le plugin. La fenêtre lance
  et récupère les extractions par ces mêmes traitements :
  « Extraire depuis la Géoplateforme » (`gpf_extraction:extract`),
  « Lancer une extraction » (`gpf_extraction:submit`), « Récupérer le résultat
  d'un job » (`gpf_extraction:retrieve`) et « Emprise d'une commune, d'un
  département ou d'une région » (`gpf_extraction:adminboundary`). Colonnes,
  filtres, relation spatiale, découpage et lots sont disponibles en
  paramètres. Le produit se désigne par une partie de son nom
  (ex. `BDTOPO_FRA`). Un [modèle prêt à l'emploi](https://ignf-xavier.github.io/qgis_gpf_extraction/aide.html#qgis-modele)
  (`.model3`) extrait autour d'une zone, avec un tampon en mètres.
- **Application automatique de styles** trouvés dans le catalogue de
  métadonnées (CSW) de la Géoplateforme pour les couches extraites, quand
  ils existent. Ils sont complétés pour qu'aucun objet ne reste caché : affichage à toutes les
  échelles, valeurs non prévues en gris, images manquantes remplacées.
- **Édition avancée du corps de requête (JSON)** en secours pour tout
  processus ou paramètre non couvert par le formulaire générique.

## Interface web (expérimentale)

Une interface web, sans rien à installer, couvre l'essentiel de ce périmètre
(emprise administrative, rectangle ou fichier GeoJSON sur le Plan IGN, produit,
tables avec choix des colonnes et filtre sur les valeurs, prédicats, projection de sortie, requête JSON/curl copiable, suivi des jobs et
liens de téléchargement directs) :
<https://ignf-xavier.github.io/qgis_gpf_extraction/>. Elle n'effectue pas le
découpage, le renommage ni le style, qui restent propres au plugin QGIS.
Elle est mise en forme avec le système de design de l'État (DSFR) et sa carte repose sur
les [extensions Géoplateforme pour OpenLayers](https://github.com/IGNF/geopf-extensions-openlayers).

La connexion s'y fait avec un **jeton Bearer collé à la main** (temporaire) : le
client OAuth2 public du Swagger refuse toute redirection vers une autre origine,
une connexion automatique exigerait un client dédié enregistré côté
Géoplateforme. Détails et développement dans [`web/README.md`](web/README.md).

## Limites connues, au stade actuel

- Le bouton de connexion autonome intégré est désactivé (aucun client
  OAuth2 public utilisable) : il faut réutiliser une configuration
  d'authentification QGIS existante.
- L'application automatique de style dépend d'une recherche heuristique
  dans le catalogue CSW (pas d'API dédiée côté service) : incomplète et
  coûteuse la première fois dans une session.
- Le service d'extraction évolue sans documentation de ses changements
  (ex. un `HTTP 500` sur 59 tables fusionnées le 2026-09-01, disparu le
  2026-09-25 ; une nouvelle sortie `jobName` refusée si demandée vide) : en
  cas de refus, le plugin affiche la requête et la réponse, copiables.

Distributed under the terms of the [`GNU General Public License v2.0` license](LICENSE).
