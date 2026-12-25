# GPF Extraction

> ⚠️ **Experimental plugin — not for production use.**
> Fork of the original *BD TOPO® Extractor* plugin by Jules Grillot,
> rewritten around the Géoplateforme's new authenticated extraction
> service and renamed **GPF Extraction**. It has been tested against the
> real service (BD TOPO and GPU_EXTRACTION processes) but has not gone
> through a full release process — expect rough edges, and please report
> anything unexpected.

[Documentation en français](README_fr.md)

## Description

### What's the point

This tool lets you extract the BD TOPO® and other Géoplateforme products
your account has access to, using the Géoplateforme's extraction service
(an OGC API - Processes service, asynchronous job-based extraction) rather
than the historical anonymous WFS.

The interface is in French, or in English when QGIS is set to any other language. The names of
buttons and messages quoted below are the French ones.

### How to use it

![The plugin window](resources/images/plugin_ui.png)

[Demonstration video, with French subtitles](https://ignf-xavier.github.io/qgis_gpf_extraction/aide.html#video) (1 min 20).

1. **Connect** to the Géoplateforme: reuse an existing QGIS authentication
   configuration — for example one already created by the official
   [QGIS Géoplateforme plugin](https://github.com/Geoplateforme/plugin-qgis-geoplateforme).
   (The built-in autonomous "Se connecter" flow is currently disabled —
   see *Known limitations*.)
2. **Choose an extent**: a rectangle (displayed map, layer extent, drawing or
   typed values), a commune, département or
   région searched by name (homonyms are disambiguated with the
   département/région code), a preset (mainland France — a bounding box, no
   single "country" entity exists — or one of the five overseas départements
   with their real boundary — Guadeloupe, Martinique, Guyane, La Réunion,
   Mayotte — shown as soon as the search field is empty), or a polygon layer
   from your project (all its
   features, or only the selected ones — several features are merged into
   a single extent). Picking a commune, département, région or preset zooms
   the map to it in the background (an immediate visual check, handy for
   homonyms), silently skipped if the canvas's projection isn't defined for
   that area (e.g. Lambert-93 for an overseas département). The extent
   summary label stays a plain bounding box even then: the precise boundary
   is still what's sent to the server. Picking an overseas département shows a warning if
   the selected product's title explicitly says it doesn't cover them (e.g.
   "France entière (hors DOM)") — a heuristic based on a naming convention,
   not an actual availability check (no API exposes one), so it stays
   silent when the title says nothing either way. Pick which spatial
   predicate(s) apply (`Intersects`, `Contains`, `Within`, `Disjoint`,
   `Touches`, `Crosses`, `Overlaps`, `Equals` — several can be checked at
   once, combined with OR), and optionally clip the downloaded features
   to the exact extent geometry (rather than getting the full geometry of
   every feature that merely crosses it) — done client-side after
   download, since the extraction service has no way to clip geometries
   server-side (checked against the real API: an `ST_Intersection`
   expression in the `attributes` input is rejected).
3. **Choose a product** from the list of processes your account has
   access to (BD TOPO® is listed first when available).
4. **Fill in the parameters**. For "ARCHIVE from VECTOR-DB" extraction
   processes (BD TOPO, GPU_EXTRACTION, ...), a dedicated table picker
   lets you check the tables you want, and automatically builds the
   spatial filter for each from your chosen extent and predicate(s). The
   output projection (`srs`) is a dropdown pre-filled with the stored
   data's native projection plus a few common ones, editable for any
   other `EPSG:xxxx` code — independent from the filter itself, which is
   always evaluated against the source data's own projection regardless
   of the output projection you pick. An advanced raw-JSON editor is
   always available as a fallback for whatever the generic form doesn't
   cover. BD TOPO® tables are grouped by theme, and "Colonnes et filtre..."
   limits, table by table, the exported columns and the requested features
   (AND/OR conditions, or a QGIS expression).
5. **Launch the extraction**. This does **not** block QGIS: the job runs
   on the server (typically several minutes) and is tracked in the
   background. You can keep working, close the progress window, or even
   close QGIS entirely — see below.
6. Once downloaded, tables with no features at all in the requested extent
   are removed from the GeoPackage, a short generation report (requested
   tables vs. delivered layers, removed empty layers, any per-file
   download failures) is shown and logged to the QGIS message panel, and
   the result — renamed to whatever you entered in "Nom du GeoPackage", if
   anything (one file per table gets its table name appended) — is added
   to your project. An existing file is never replaced: the new one is
   numbered. The result is clipped to the extent first if you asked for it (the
   clipped layers are then saved to a `…_decoupe.gpkg` file; the downloaded
   file keeps the whole geometries). Any style published for the
   product on the Géoplateforme's metadata catalog (CSW) is looked up and
   applied automatically per table — if several styles could match a
   table, you're asked which one to use. Styles are applied
   at every scale, values they don't provide for are drawn in grey and
   missing images are replaced by a dot. *(See Known limitations: this
   style lookup can take about 35 seconds the first time in a QGIS
   session.)*

The window launches and retrieves extractions through Processing algorithms,
also available in the toolbox, in models and in batch runs, with the account
signed in from the plugin:

| Algorithm | What it does |
|---|---|
| `gpf_extraction:extract` | launches, waits, downloads and loads |
| `gpf_extraction:submit` | launches the job and returns at once |
| `gpf_extraction:retrieve` | waits if needed, downloads, clips and loads the result of a job |
| `gpf_extraction:adminboundary` | polygon layer of a municipality, department or region, by name |

Columns, filters (QGIS expressions), spatial relation, clipping and split into
batches are parameters too. The product is given by part of its name (e.g.
`BDTOPO_FRA`, the most recent edition is picked). A [ready-made model](https://ignf-xavier.github.io/qgis_gpf_extraction/aide.html#qgis-modele)
(`.model3`, help in French) extracts around a zone, with a buffer in metres.

### Extent sent, predicates and split extractions

The extraction service has **no extent input shared by all tables**: the contour is copied into the filter of
**each table**, and the service refuses any request above about **256 KB** (HTTP 500 at creation, measured between
256,500 and 262,000 bytes for the whole body). A detailed département contour weighs hundreds of KB. The plugin
therefore reduces it before sending, and says in the dialog what is actually sent:

- **Contour sent to the server** (list in the "Emprise" group): *automatic* (default) — precise contour if it fits
  the budget (200 KB for the whole request), else simplified (10 to 250 m) **then grown by the same tolerance**, so
  the extent stays covered; else bounding rectangles, else the bbox. The tolerance is chosen from the **encoded
  size** of the filter. *Precise contour*, *rectangles* or *single rectangle* can be forced.
- **Compact encoding**: the contour is sent as hexadecimal TWKB (`ST_GeomFromTWKB`), about 4.6 times lighter than
  WKT, so a finer contour fits in the same weight.
- **Predicates**: `Contains`, `Within`, `Touches`, `Crosses`, `Overlaps` and `Equals` all imply `Intersects`;
  ticking `Intersects` with any of them returns exactly the rows `Intersects` alone does. The plugin then sends
  `Intersects` only (and says so). `Disjoint`, the opposite of `Intersects`, is kept.
- **Split into several extractions**: when one request would degrade the contour (simplification above 50 m,
  rectangles or bbox) but a few batches of tables would keep it faithful, a checkbox offers to spread the tables
  over N extractions started **one after the other** (the service accepts one job at a time). Each batch has its
  own `lotN` sub-folder and GeoPackage. Closing QGIS between two batches is fine: the "Jobs en cours" window
  offers to **resume the remaining batches**. Cancelling a batch drops the following ones.

### Tracking jobs — "Jobs en cours"

A job keeps running on the Géoplateforme's server independently of QGIS.
The **"Jobs en cours"** entry in the plugin's menu lists every job you've
launched from this installation, most recent first — its status (running / ready to
download / downloaded, with its destination folder), an optional comment
you can set when launching to tell jobs apart, and actions to refresh its
status, download its result, open its folder, or forget it. "Journal..."
shows the log of a failed job; "Relancer..." sends the same request again,
under the name you choose, and the "Relance" column links the two jobs.

Closing QGIS loses nothing: the job keeps running on the server and stays
listed next time you open QGIS. You are only asked to confirm if a result
download is in progress at that moment (it would be interrupted). If a job isn't listed (e.g. it was launched
before an update of the plugin, or from a different installation), use
**"Importer les jobs du serveur"** in that same dialog to fetch it back
from the Géoplateforme. Jobs you have forgotten or cancelled are not
imported again.

## Known limitations (experimental status)

- The exact request body accepted by each process is inferred at runtime
  from what the API returns (`GET /processes/{id}`), since it isn't fully
  typed in the service's OpenAPI description. It has been validated live
  against the "BD TOPO" and "GPU_EXTRACTION" processes; other processes
  may need adjustments via the advanced JSON editor.
- The autonomous "Se connecter" button is disabled: the public OAuth2
  client used by the official Swagger UI (`gpf-swagger`) does not accept
  a local callback redirect. A dedicated OAuth2 client registered with
  the Géoplateforme would be required to re-enable it. Until then, reuse
  an existing authentication configuration (e.g. from the official QGIS
  Géoplateforme plugin).
- Automatic styling only works for products actually referenced in the
  Géoplateforme's metadata catalog with a style resource attached (BD
  TOPO has one; not every product does — GPU_EXTRACTION currently
  doesn't). When none is found, the result is loaded with QGIS's default
  rendering.
- If the server returns the result as a compressed archive (`compression`
  parameter explicitly set to `7zip`), the plugin does not extract it —
  7-Zip (or equivalent) is needed. Leaving `compression` unset avoids this
  entirely.
- **Service errors**: when the service rejects a request, a window shows
  the request sent and the response received (selectable text, "Copier"
  button), so it can be replayed or reported as is. History: on 2026-09-01,
  with "Fusionner toutes les tables en un seul fichier" (merge into one
  file) enabled, the service returned `HTTP 500` from 59 tables (BD TOPO®
  all themes) while 58 went through, whichever table was excluded; this was
  no longer reproducible on 2026-09-25 (59 merged tables accepted). The
  plugin doesn't prevent anything upfront; on a 500 with merging enabled, a
  message adds this lead to the error dialog.
- **Silent empty results**: separately from the above, a job can be
  reported successful by the service while delivering a well-formed but
  entirely empty GeoPackage (no layer at all) — observed once, in a few
  seconds, on a 10-table nationwide extraction, far too fast for genuine
  nationwide processing (a real one took ~40 minutes and 6.9 GB with the
  exact same request replayed right after). Not reproduced on demand, so
  treated as an intermittent service-side issue rather than a plugin bug.
  The plugin shows a clear warning instead of silently leaving an
  unreadable-looking result.
- **Administrative search** now queries the Géoplateforme's own geocoding
  API (`index=poi&category=administratif&returntruegeometry=true`), instead
  of `geo.api.gouv.fr` used until 3.4.3 (which stopped returning a boundary
  for départements and régions entirely, only communes) or the raw ADMIN
  EXPRESS WFS used briefly in 3.4.4 (three separate queries, one per
  administrative level, sorted by hand) — the geocoding API searches all
  three levels in a single call with its own relevance ranking, and can
  return the actual boundary on request rather than just a point. The
  "France métropolitaine" preset remains a fixed bounding box (no single
  "country" entity exists); the overseas département presets use their real
  boundary, fetched from the WFS directly by INSEE code (no ambiguity to
  resolve there, so no need for the geocoding API's relevance ranking).
### ⚠️ Style discovery via the CSW catalog is a workaround, not a real solution

**Whether a style (SLD) exists for a product isn't exposed by the
extraction service itself.** The plugin infers it by querying the
Géoplateforme's general metadata catalog (CSW): it downloads the full
list of catalog records to find the extracted product's record by title
matching, then looks for an online resource that looks like a style, then
matches each `.sld` file in the found package to a table through a
name-matching heuristic (versioned product prefix, French articles
tolerated). Findings from real-world testing on BD TOPO® (the
better-covered of the two products tested):

- **34 of the 59 tables** in the "BD TOPO® tous thèmes" product have
  **no** style published in the corresponding IGN package (25 do) — a
  genuine absence on IGN's side, verified one by one, not a plugin
  matching defect.
- **Styles that hide features**: every rule is limited to a scale range, none
  provides for unlisted values, some images they refer to are missing from the
  package, and two files only define labels (QGIS's default symbol is then
  kept). The plugin completes the styles after applying them.
- **11 of the 36 SLD files** in that same package don't correspond to
  **any** of the 59 tables (orphan styles — categories or tables absent
  from this specific product).
- **At least 4 distinct naming inconsistencies** between SLD files and
  tables (an IGN typo, two missing French articles on either side, and a
  genuine false positive — a runway style getting wrongly attributed to
  the whole-airfield table) had to be fixed one by one on the client
  side, through a non-trivial matching heuristic — with no guarantee it
  covers every case for this product, let alone others.
- **The CSW catalog isn't built for this kind of search**: server-side
  full-text search (`GetRecords` with a CQL/OGC Filter constraint)
  consistently fails (server error), forcing a full catalog download
  (several hundred records) to filter client-side — measured at about 30
  seconds. This cost is now hidden by a background prefetch when the
  extraction dialog opens (while the user configures the rest), but it
  remains entirely due to the lack of a search mechanism fit for this
  purpose.

**A dedicated service, tied to the extraction service, that directly
reports — for a given product or stored data — whether one or more SLD
styles exist and where to fetch them, would make this feature
considerably simpler and more reliable,** instead of this costly,
heuristic workaround through a general-purpose metadata catalog that
wasn't designed for this use case.

See also the [CHANGELOG](../CHANGELOG.md) for the detailed version history.

## Reference

- Plugin documentation and tutorial (in French): <https://ignf-xavier.github.io/qgis_gpf_extraction/aide.html>
- Extraction service Swagger: <https://data.geopf.fr/extraction/swagger-ui/index.html>
