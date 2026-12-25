# CHANGELOG

The format is based on [Keep a Changelog](https://keepachangelog.com/), and this project adheres to [Semantic Versioning](https://semver.org/).

<!--

Unreleased

## version_tag - YYYY-DD-mm

### Added

### Changed

### Removed

-->

## 0.1.0 - 2023-07-30
- First release
- Generated with the [QGIS Plugins templater](https://oslandia.gitlab.io/qgis/template-qgis-plugin/)

## 0.2.0 - 2023-09-22
- Bug correction
- Github Documentation
- Code commenting

## 1.0.0 - 2023-12-10
- Sphinx documentation
- Geoplateform's URL
- Search bar to look for specific data
- CRS bug correction

## 1.1.1 - 2025-04-18
- Correct Internet Checker
- Add French Translation
- Transfer Git repo to FramaGit

## 1.2.1 - 2025-05-25
- Add style to saved layer
- Correct group insertion bug
- Correct minimize window when drawing an extent on linux
- Minor translation correction

## 2.0.1 - 2026-01-02
- PyQT 6 compatibility
- Allow the user to extract WFS data

## 2.0.2 - 2026-02-03
- Add log after extraction to have more detail on what's missing

## 3.0.0 - 2026-08-15 [EXPERIMENTAL]
- Replace the anonymous WFS flow with the Géoplateforme's new authenticated extraction service (OGC API - Processes)
- Add OAuth2 authentication (reuse of an existing QGIS authentication configuration, e.g. from the official QGIS Géoplateforme plugin)
- Add administrative extent search (commune, département, région), in addition to the drawn BBox
- Support any product the authenticated user has access to, not just BD TOPO®
- **Not yet validated against the live API at release time — experimental**

## 3.1.0 - 2026-08-15 [EXPERIMENTAL]
- **Plugin renamed from "BD TOPO® Extractor" to "GPF Extraction"**
- Fix input parsing against the real API (the service uses each input's `title` as its identifier, with a couple of exceptions documented by the official guide, e.g. `lifetime` for the retention duration)
- Add a table picker (with automatic `ST_Intersects` spatial filtering) for "ARCHIVE from VECTOR-DB" extraction processes (BD TOPO, GPU_EXTRACTION, ...)
- Align default values with the official documentation: prefer GPKG output format, enable `append` only for multi-layer formats (GPKG/PGDUMP), don't send an unset retention duration
- Validated live against the real API (BD TOPO and GPU_EXTRACTION processes) — still experimental for other processes

## 3.2.0 - 2026-08-16 [EXPERIMENTAL]
- Extraction jobs are tracked in the background (non-blocking) and persist across QGIS restarts: new "Jobs en cours" menu to list, refresh, download, open the folder of, forget, or import from the server any job launched from this installation
- Fix result download: the `extractData` link is an Atom feed listing the actual downloadable files, not a direct file link — was previously downloading the wrong content because of server-side content negotiation combined with a QGIS HTTP cache quirk
- Automatic styling: styles referenced for a product in the Géoplateforme's metadata catalog (CSW) are downloaded and applied to matching layers, with a picker when several styles match the same layer; fixed a mislabelled character encoding in IGN's SLD files that corrupted accented legend labels
- Don't send optional enum inputs unless the user picked a value (was forcing 7z compression by default on every extraction)
- Prevent launching an extraction without any table selected in the table picker
- Disambiguate homonym communes in the administrative extent search with their département/région code
- Fix the extraction window not resizing to fit dynamically-added content (table picker, etc.)
- Remove the drawn-extent rectangle left on the map canvas after closing the dialog
- Replace a sublayer-loading API removed in recent QGIS versions (`QgsVectorLayer.sublayerSeparator`) with the current recommended one
- A couple of PyQt6/QGIS 4 compatibility fixes (`exec_()` removed in Qt6)

## 3.2.1 - 2026-08-18 [EXPERIMENTAL]
- Fix a QGIS freeze with no recovery path: network calls had no timeout at all, so a stalled request (including a synchronous OAuth2 token refresh triggered internally by QGIS) could hang the whole UI thread indefinitely; requests now abort after 30s (10 minutes for downloads) with a clear error message instead
- Fix the "Aide"/"Help" menu entry duplicating on every hot-reload of the plugin
- Fix the BBox draw tool staying active after drawing a rectangle, causing further map clicks to keep redrawing it instead of behaving normally
- `download_all_results` no longer loses the files it already downloaded successfully if one of several downloads fails partway through the batch
- Add a small generation report after a job completes: number of tables requested vs. layers actually delivered, and any per-file download failures
- Clarify the `append` input's label in the parameter form ("Fusionner toutes les tables en un seul fichier") instead of showing the raw API field name — the id sent to the server is unchanged
- Fix a typo in one of IGN's published SLD style file names (`hydrograpgique` instead of `hydrographique`) that prevented automatic styling of the `surface_hydrographique` table
- Fix a false-positive style match: `piste_aerodrome.sld` (a runway style) was wrongly attributed to the `aerodrome` table instead of `piste_d_aerodrome`, because the previous matching heuristic tolerated any suffix match rather than an exact one after stripping a recognized product prefix and French articles (`de`/`du`/`des`/`la`/`le`/`les`)

## 3.3.0 - 2026-08-19 [EXPERIMENTAL]
- Tables with no features at all in the requested extent are now automatically removed from the downloaded GeoPackage, instead of being added to the project as empty layers
- The generation report (requested tables vs. layers delivered, empty layers removed, per-file download failures) is now also logged to the QGIS message panel — not just shown in the transient job-tracking window or end-of-download dialog, which could be missed or lost (e.g. if QGIS becomes unresponsive around that time)
- Fix a false "mismatch" warning in that same report: the count of delivered layers was taken *after* removing empty ones, so it always looked lower than the number of tables requested, even though removing them on purpose is the whole point
- Major performance fix: looking up a product's style went through the Géoplateforme's CSW metadata catalog (~300 records), re-downloaded in full on *every single* extraction because its cache lived on a short-lived, per-call client instance and was therefore never actually reused. Measured in real conditions: ~35 seconds spent just on this lookup, blocking the QGIS UI thread the whole time — the most likely explanation for a QGIS freeze/crash report after downloading a large multi-table result. The cache is now shared for the whole QGIS session: the first lookup still costs ~35s (server-side catalog size, largely out of the plugin's control), every subsequent one in the same session is near-instant
- Document, as a known limitation, that style (SLD) availability isn't exposed by the extraction service itself — it's inferred through this indirect, heuristic CSW catalog lookup — and note the need for a dedicated SLD-discovery service tied to the extraction service

## Interface web 0.4.0 - 2026-10-03 [EXPERIMENTAL]
- The steps (connection, extent, product, parameters, request, jobs) are now collapsible DSFR accordions, each with a status badge. « Continuer » closes a step and opens the next one, the connection step moves on by itself once a token is accepted, and the parameters and request steps are disabled until a product is chosen
- « Jobs suivis dans ce navigateur » is now paginated (5 per page, newest first, same DSFR pagination as the server list) and gets an « Oublier les jobs terminés ou en échec » button; it used to be one long list
- The product list is a plain DSFR radio group instead of a scrolling box (the filter field only appears with more than 12 products). One job covers a single product, and the service refuses a second concurrent job (HTTP 429, no server-side queue), so choosing several products is not offered
- Buttons with an icon inside a DSFR button group now show their label (`fr-btns-group--icon-left`)
- The QGIS plugin itself is unchanged by this entry (no new plugin version)

## Interface web 0.3.0 - 2026-10-03 [EXPERIMENTAL]
- New « Jobs du serveur » list: every job of the account, newest first, with a status filter and DSFR pagination (5 per page). The whole list is loaded once (following the service's `next` links, the service returns oldest first and gives no total) and paged in the browser, so changing page makes no request and does not refresh the page. « Suivre » adds a job to the tracked list, « Résultats » shows its files in place. It replaces the old « Importer les jobs du serveur » button, which dumped every job into the tracked list
- Fix: the extent (selection) layer no longer shows up in the layer switcher, where it could be removed; it is now an unmanaged layer drawn above the map layers
- The QGIS plugin itself is unchanged by this entry (no new plugin version)

## Interface web 0.2.0 - 2026-10-03 [EXPERIMENTAL]
- The web interface now uses the French State design system ([DSFR](https://www.systeme-de-design.gouv.fr/) 1.14.4: header, tabs, forms, alerts, badges, modals, light/dark theme chooser), self-hosted rather than loaded from a CDN
- The map now uses OpenLayers and the Géoplateforme extensions for OpenLayers ([geopf-extensions-openlayers](https://github.com/IGNF/geopf-extensions-openlayers) 1.0.0-beta.15, DSFR theme): Plan IGN, aerial photographs and administrative limits layers, layer switcher, address search, zoom, mouse position and attribution controls. The rectangle is drawn with OpenLayers' `Draw` interaction. Leaflet is gone
- The site is now built (esbuild, `npm run build` in `web/`) and CI publishes `web/dist`; dependencies are pinned by `web/package-lock.json`. The map loads the Géoplateforme `essentiels` configuration from `raw.githubusercontent.com` at runtime; if it is unavailable the map shows a message and the rest of the page keeps working
- The QGIS plugin itself is unchanged by this entry (no new plugin version)

## Interface web 0.1.0 - 2026-10-03 [EXPERIMENTAL]
- New experimental web interface in `web/`, published on GitHub Pages (<https://ignf-xavier.github.io/qgis_gpf_extraction/>): static site, no build step, native ES modules (Leaflet and proj4 from jsDelivr with SRI hashes). The QGIS plugin itself is unchanged by this entry (no new plugin version)
- Same functional scope as the plugin's extraction dialog, minus the QGIS-side post-processing (clip, GeoPackage renaming, styling): administrative search (commune/département/région through the Géoplateforme geocoding API, precise boundary) and presets (mainland France, the 5 overseas départements with their real boundary), hand-drawn or typed rectangle, all shown on the Plan IGN; product and table picker; multiple geometric predicates combined with OR; output projection; format, merge and retention fields; copyable JSON/curl request; job tracking with cancel/forget/import, direct download links
- Carries over the lessons learned on the plugin: the spatial filter uses the precise boundary (`ST_GeomFromText`) in the stored data's *native* SRID, independent of the chosen output projection; `jobName` is not requested; service errors are shown with the request sent and the response received, copyable (never the token); an overseas département gets a warning when the product title says "hors DOM"; results get heuristic warnings (very fast completion, very small file) for the empty-GeoPackage case seen once on a 10-table nationwide extraction
- Authentication: a Bearer token pasted by hand (kept in memory, or in `sessionStorage` on request, never `localStorage`; sent only to `data.geopf.fr`). Verified against the real services: CORS is open on the extraction API, geocoding, WFS, WMTS and downloads, but the public `gpf-swagger` OAuth2 client refuses a redirect to another origin (HTTP 400) and has the device flow disabled — so automatic login needs a dedicated client registered on the Géoplateforme side. The Authorization Code + PKCE code is already in place, inactive until `OIDC.clientId` is set in `web/js/config.js` (the PKCE challenge is checked against the RFC 7636 test vector)
- 27 unit tests (`node --test web/tests/`) run in CI before each deployment (`.github/workflows/web-pages.yml`), which publishes only the site files

## 3.15.1 - 2026-12-25 [EXPERIMENTAL]

- « Jobs en cours » asks where to save the result of a job that has no folder (launched by an algorithm or imported from the server), instead of writing it to the system temporary folder (help page: web 0.13.1)

## 3.15.0 - 2026-12-25 [EXPERIMENTAL]

- The window launches and retrieves extractions through Processing algorithms (launch, follow, batches, "Jobs en cours"): one code for the window, the toolbox and models
- New algorithms: launch an extraction without waiting (`gpf_extraction:submit`), retrieve the result of a job (`gpf_extraction:retrieve`), boundary of a municipality, department or region (`gpf_extraction:adminboundary`)
- A job launched by the extraction algorithm now appears in "Jobs en cours"
- The server log of a successful job is shown one entry per line, like the log of a failed one
- New parameters of the extraction algorithm: columns, filters written as QGIS expressions, spatial relation, outline sent, clipping, job name, file name and split into batches; the parameters of 3.14.0 are unchanged
- A file name chosen at launch is now applied to the downloaded file even when the result is not added to the project (help page: web 0.13.0)

## 3.14.0 - 2026-12-25 [EXPERIMENTAL]

- Works with QGIS 4: every request to the service failed before
- QGIS 3.40.4 reads no image from a catalogue style: the matching features were not drawn, they now get a plain symbol
- Processing algorithm: the product can be given as part of its name (e.g. `BDTOPO_FRA`, the most recent edition is picked) instead of its identifier, which is shown nowhere; a name matching several products lists them
- Processing algorithm: runs in the background, QGIS no longer freezes while the job runs; run from a model, a failure now says why
- Ready-made model (`.model3`) to extract around a zone with a buffer in metres, documented on the help page (web 0.12.0)
- Demonstration video with French subtitles on the help page, made by `tools/demo_video.py`

## 3.13.1 - 2026-12-24 [EXPERIMENTAL]

- Cancelling a job that the server refuses to stop no longer removes it from the list: the plugin keeps following it
- English interface: table theme names no longer come back to French
- README screenshots replaced by the current window
- Downloading or renaming a result no longer replaces a file of the same name in the output folder: the new file is numbered (`_2`, `_3`...)
- Sign-in window: "Géoplateforme account"
- No contact email in the plugin metadata; contact goes through GitHub

## 3.13.0 - 2026-12-24 [EXPERIMENTAL]

- The plugin is available in English: shown when QGIS is set to any language other than French
- Translation files of the former WFS plugin replaced; `tools/update_translations.py` updates and compiles the English file
- Documentation corrected: one file per table when merging is unticked, files of the same name replaced, cancelling and importing jobs, retention field, split extractions; per-table filters, themes and Processing algorithm added to the plugin README files; developer pages updated; plugin description in the plugin manager

## 3.12.1 - 2026-12-24 [EXPERIMENTAL]

- Documentation brought up to date: README files, help page, web page documentation and screenshots; the Sphinx usage pages described the former WFS plugin and now point to the online documentation
- The plugin's built-in help page redirects to this documentation
- The developer pages inherited from the former WFS plugin are removed
- The tooltip of the clipping option says where the clipped layers are saved

## 3.12.0 - 2026-12-24 [EXPERIMENTAL]
- "Relancer..." lets the new extraction be named (the original name is proposed).
- The jobs window links a relaunched job and its origin, both ways, in a new "Relance" column.
- Catalogue styles no longer hide features: every rule is extended to all scales, values that a style does not provide for are drawn in grey ("Autres objets"), and images missing from the style package are replaced by a dot (no more "?" symbols).
- "Découper les couches à l'emprise": the clipped layers are saved in a `<name>_decoupe.gpkg` file beside the download instead of being temporary layers, lost when QGIS closed. The downloaded file is left whole.
- Jobs window: most recent jobs first; a cancelled job is labelled "Annulé" rather than failed.
- Monitoring window: a status message is written once instead of at every check; the end-of-job banner uses the extraction's name.
- Web page (0.11.0): the places found by the search appear under the search field, above the presets.

## 3.11.0 - 2026-12-24 [EXPERIMENTAL] (web 0.10.0)

- The reason why a job failed can now be read and copied: the service puts the processing log in the error it answers to `GET /jobs/{jobID}/results`. Plugin: the monitoring window shows it ("Copier le journal") and the jobs window has a "Journal..." button; Processing algorithm: it is written to the algorithm's log; web page: "Voir le journal" on a failed job. Anything that looks like a sign-in token is masked
- The service writes its processing log as a list on a single line: it is shown one entry per line

## Web 0.9.1 - 2026-12-24 [EXPERIMENTAL] (plugin unchanged, still 3.10.0)

- Fix downloading results from the web page: the service now answers `403 Forbidden` to the result feed and files without authentication. The page sends the token (to the service host only) and saves the files itself
- Documentation rewritten: QGIS plugin first, then the web page, with a side menu and screenshots

## 3.10.0 - 2026-12-23 [EXPERIMENTAL] (web 0.9.0 + documentation)

- Checked against the extraction API 1.20.4 (the plugin was written against 1.0.0)
- Fix: "Importer les jobs du serveur" read only the first page of the job list, which holds the **oldest** jobs; all pages are now read and the 50 most recent imported
- The comment is also sent as the job's name (`outputs.jobName`), and imported jobs show their name. If the service refuses the request with a name, it is sent again without it
- New "Relancer..." button in the jobs window: runs the same request again (tables, zone, filters, format), read from the service (`GET /jobs/{jobID}/inputs`), after confirmation
- Fix: a saved sign-in whose QGIS configuration had been deleted still showed "Connecté" and every request failed with 401; it now counts as not connected
- Documentation and tutorial page on the web site (`aide.html`); the plugin's "Documentation" button and Help entries open it

## 3.9.1 - 2026-12-10 [EXPERIMENTAL] (web unchanged, still 0.9.0)

- Extent modes folded (plugin): only the content of the chosen mode (rectangle, administrative extent, project layer) is shown; the other two shrink to their checkbox
- Fix: the rectangle fields showed ±1.8e308 (QGIS's "null" rectangle) until a rectangle was chosen; they are now empty

## 3.9.0 - 2026-12-10 [EXPERIMENTAL] (web 0.9.0)

- **Tables grouped by theme (plugin and web).** For BD TOPO® products (complete or differential), the tables are listed under the themes of IGN's BD TOPO® documentation: Administratif, Adresses, Bâti, Hydrographie, Lieux nommés, Occupation du sol, Services et activités, Transport, Zones réglementées. A theme's checkbox ticks or unticks all its tables and shows how many are ticked ("Transport (3/14)"). The service gives no theme for a table, so the grouping comes from one file shared by the plugin and the web page (`gpf_extraction/resources/table_themes.json`); a table that file does not know (a new table of the product) goes into "Autres", so it is never lost. Other products keep a flat list. Plugin: themes folded, a search unfolds the themes that still have matching tables
- Tests: shared cases for the grouping (`tests/fixtures/table_themes_cases.json`), including the 59 tables offered by the service for BD TOPO® (all classified); 62 plugin tests, 74 web tests

## 3.8.0 - 2026-12-10 [EXPERIMENTAL] (web 0.8.0)

- **AND / OR groups in the value filter (plugin and web).** The conditions of a table are combined with AND ("toutes les conditions") or OR ("au moins une condition"), and can be grouped, each group with its own combination: for example (height > 10 OR nature = Église) AND state = En service. Same model and same SQL on both sides, played against new shared cases (`trees` in `tests/fixtures/attribute_filter_cases.json`). The filter as a whole is still combined with AND to the spatial filter
- **QGIS expression (plugin).** A second tab "Expression QGIS" in the table dialog takes a QGIS expression, typed or built with QGIS's expression builder ("Expression QGIS..." button, with the table's columns), and translates it into SQL for the service (`gpf_extraction/core/expression_sql.py`). Accepted: AND, OR, NOT, parentheses, comparisons, LIKE / ILIKE, IN, BETWEEN, IS NULL, + - * /, `||` and the functions lower, upper, length, trim, coalesce, abs. Anything else (other functions, `$area`, geometry, regular expressions) is refused with its reason before the launch, instead of making the job fail on the service a few minutes later. Values are rewritten as SQL literals
- Tests: 3 for the expression translator and 2 for the table dialog (groups, expression) in QGIS, 1 shared case set for groups (57 plugin tests); 1 for groups in the request (71 web tests)

## 3.7.0 - 2026-12-10 [EXPERIMENTAL] (web 0.7.0)
- **Columns and value filter per table (plugin and web).** For each table, choose the exported columns (all by default; the geometry column is always kept) and add conditions "attribute, operator, value" without writing SQL: equal, different, lower, greater (or equal), contains, starts with, in a list, empty, not empty. Conditions are combined with AND, and with AND to the spatial filter. Values are always written as SQL literals (quotes doubled, numbers checked, `LIKE` wildcards escaped). Same rule on both sides (`gpf_extraction/core/attribute_filter.py`, `web/js/attribute-filter.js`), played against the same shared cases (`tests/fixtures/attribute_filter_cases.json`). The request size budget counts the chosen columns and the filter text. An invalid condition blocks the launch with its reason
- **Extent (plugin).** The rectangle mode uses QGIS's own extent widget (current map extent, extent of a layer, draw on the canvas, typed coordinates), with a fallback to the plugin's drawing tool on QGIS versions without it. In "selected features" mode the extent now follows the selection made in QGIS while the dialog stays open. Switching modes always recomputes the extent: the previous mode's extent could stay in place, unseen. A checkbox shows on the map, as an orange dashed outline, the extent actually sent (precise, simplified, rectangles or bbox), in the canvas projection
- **Extent (web).** New "Fichier GeoJSON" tab: polygons from a GeoJSON file, read in the browser, reprojected when the file declares another projection (legacy `crs` member, e.g. Lambert-93); clear refusals for points/lines or undeclared projected coordinates
- **Projections named.** Output projections are listed with their name ("EPSG:2154 — RGF93 v1 / Lambert-93"); the plugin also offers the QGIS project's projection
- **Same error hints in both tools**, by HTTP status (400, 401, 403, 404, 429, 5xx, network), including the merge hint on a 500. The plugin's inherited English "rectangle is very large" warning is removed: the request size is already handled
- **End of job signalled.** Plugin: message in the QGIS message bar with a "Voir le suivi" button, and the QGIS window flashes in the taskbar. Web: tab title prefixed ("✓ Terminé —") until the page is back in focus, browser notification when allowed at launch, screen-reader announcement
- **One-line summary** above OK in the plugin dialog (extent, product, tables with filtered / reduced counts, format, projection, batches, destination)
- **Processing algorithm** "Extraire depuis la Géoplateforme" (`gpf_extraction:extract`): product id, tables (empty = all spatial tables), a polygon layer (selected features honoured) or a rectangle extent, format, merge, output projection, output folder, load into the project. Same request as the dialog (native projection, contour fitted to the size budget, reported in the log); runs on the main thread, polls the job, deletes it on cancel, downloads and removes empty layers
- The relations building logic moved from the table picker to `gpf_extraction/core/relations.py`, shared by the dialog and the algorithm (byte budget unchanged)
- Tests: 51 plugin tests (17 new: shared filter cases, relations with options, dialogs built without network — extent widget, followed selection, mode switch, columns and filter dialog, algorithm parameters, error hints) and 69 web tests (13 new: shared filter cases, relations with options, GeoJSON import incl. Lambert-93, projection names). Checked in a browser against a simulated service (GeoJSON import, columns and filter editor, launch blocked then unblocked, end-of-job title) and loaded in QGIS 3.44 (algorithm registered)

## 3.6.0 - 2026-10-04 [EXPERIMENTAL] (web 0.6.0)
- **The real limit of the service is now measured.** One table, a selective filter on a small extent, padded to a given request size, creation of the job only: bodies of 195 187, 228 000, 250 500 and 256 500 bytes were accepted and ran ("Données extraites"); 262 000, 465 495 and 600 000 bytes were refused with `HTTP 500` at creation. The limit therefore applies to the **size of the whole request body** (not to each filter, not to the number of tables: 59 BD TOPO® tables = 34 KB went through) and lies between **256 500 and 262 000 bytes** (probably 256 KiB = 262 144 measured on a slightly larger representation on the server side). A 3 × 190 KB request (572 KB) had been refused for that reason. The 3.5.1 budget (60 KB, an interpolation) was 4 times too cautious: the default is now **200 KB**, a margin of at least 20 % under the lowest refused size. The exact threshold between 256 500 and 262 000 was not searched further. Plugin and web
- **TWKB encoding of the extent (C1).** The contour is sent as `ST_SetSRID(ST_GeomFromTWKB(decode('…','hex')), srid)` instead of WKT: 4.5 bytes per vertex instead of 21 on a detailed contour (÷ 4.6 on the Guadeloupe), a bit more on simplified ones. Checked on the service: the function runs, and a server-side comparison with the WKT polygon (`ST_Equals`) holds — while the same test with a polygon shifted by 1e-6° (≈ 10 cm) fails, so the test is sensitive. Checked on a 4-vertex square only; the full contour (465 KB) is above the limit and could not be tried the same way. Coordinates are written with 6 decimals in degrees / 2 in metres, one decimal less for contours simplified then grown by at least 10 m. Encoders written twice (`gpf_extraction/core/twkb.py`, `web/js/twkb.js`) and compared byte for byte on a reference vector
- **Contour chosen from its real encoded size (C2).** Instead of estimating a vertex count × a cost per vertex, the tolerance (10 → 250 m) is chosen so that the *encoded* filter fits what remains of the budget once table names and columns are counted, shared between the copies of the contour (tables × predicates). Simplified contours and encoded sizes are cached between budgets. On the web page the contour is reprojected to the native projection before measuring, as it will be sent
- **Fewer copies when several predicates are ticked (C4).** `Contains`, `Within`, `Touches`, `Crosses`, `Overlaps` and `Equals` all imply `Intersects`, so `Intersects OR Contains` returns exactly the same rows as `Intersects` alone: only `Intersects` is sent, and the interface says so. `Disjoint`, the opposite of `Intersects`, is the exception and keeps the whole request. The `EXISTS (SELECT … s WHERE P1 OR P2)` form with a single copy, which the service does run, was **not** adopted: the sub-select depends on the outer row, so PostgreSQL would evaluate it row by row without the spatial index, a risk on tables with millions of rows that the 5-minute jobs could not measure
- **Extraction split into successive jobs (C5).** When one request would degrade the contour (simplified above 50 m, rectangles or bbox) but at most 8 batches of tables keep it faithful, a "split into N successive extractions" option appears (off by default). The service accepts one job at a time (HTTP 429): the next batch starts when the previous one is finished or failed. Plugin: one sub-folder `lotN` and one GeoPackage per batch, remaining batches kept in the QGIS settings and resumable from "Jobs en cours" after a restart, cancelling a batch cancels the rest. Web: batches launched by the page itself, which has to stay open until the last one. Example: 59 BD TOPO® tables on the Guadeloupe — one request has to fall back to a bounding box, 5 batches of 12 tables keep a 50 m contour
- Tests: 6 for the batch runner with a fake client (one at a time, once only, retry on 429, queue dropped on another refusal or on cancellation), 6 for TWKB, 7 for predicates/batches and 2 for the byte-based fit and the TWKB helpers (Python, 33 plugin tests in all); 5 for TWKB and 5 for predicates, batches and byte budgets in Node (56 web tests in all). Checked in a browser against a simulated service with the 59 BD TOPO® tables (which caught a missing import) and in the real QGIS dialog. End to end on the real service (plugin, Territoire de Belfort, 6 light tables, budget lowered by hand to force 2 batches of 3 tables): batch 1 started with its `lot1` folder, its `belfort_lot1` name and the second batch kept in the settings; the service then left batch 1 in "mise à disposition des résultats en cours" for more than 30 minutes (a service-side stall, see the findings document), so the job was deleted on the server, and the monitor, seeing it end, started batch 2 on its own (`lot2`, `belfort_lot2`, 3 tables) and emptied the queue. Batch 2 stalled the same way after 15 minutes and was deleted: no job started that day got past that phase, so the download of a finished batch into its sub-folder could not be checked on the real service
- Open points, written down in `constat_taille_filtre_spatial_extraction.md`: the exact limit, the server-side validation of filters, an extent shared by all tables (S3), and the 5-minute floor of a job even on a tiny extent

## Web 0.5.2 - 2026-10-03 [EXPERIMENTAL] (plugin unchanged, still 3.5.1)
- Fix (web): the simplified boundary is no longer left to trim the coast. Until now the page applied a plain Douglas-Peucker simplification, so with the 3.5.1 budget the Guadeloupe was sent simplified at 250 m and could lose up to 250 m of coast (and with it features near the shoreline) — a data loss the plugin never had. The page now does what the plugin does: each part is simplified, then grown by the same tolerance (mitre join, limit 2), then merged, using [JSTS](https://github.com/bjornharrtell/jsts) 2.12.1 (EDL-1.0/EPL-1.0, BSD-style), imported module by module (+~290 KB on the 2.5 MB bundle)
- Measured on the real Guadeloupe boundary (3 tables, 60 KB budget): 452 vertices, 28 KB request, **0 m² of the original extent left uncovered** (computed with a boolean difference), about 0.7 s to compute in Node. With 10 tables the budget (272 vertices) is out of reach even at 250 m, so the page falls back to the single bounding box
- Tests: the coverage test now checks that every original vertex lies inside the grown boundary (a boolean difference cannot be used on the synthetic test island, which is itself invalid)

## 3.5.1 - 2026-10-03 [EXPERIMENTAL]
- Fix: the 3.5.0 budget (1 MB per request) was far too generous and did not actually cure the `HTTP 500` it was written for. Tested live from the plugin on the same case (Guadeloupe, Nature en Ville, 3 tables, GPKG, EPSG:4326, merged): ~190 KB per table filter (572 KB request, boundary simplified at 10 m) was still refused with `HTTP 500` ("Erreur lors de la création du processus d'extraction"), while ~10 KB per filter (31 KB request, 472 vertices, simplified at 250 m) was accepted and the job ran. The real threshold lies somewhere in between and is not measured yet
- The default budget is now 60 KB per request (plugin `DEFAULT_BUDGET_BYTES`, web `FILTER_BUDGET_BYTES`), i.e. about twice the request that went through, with the same 100-vertex floor: with 3 tables the Guadeloupe is sent simplified at 100–250 m instead of 10 m, and with many tables it falls back to rectangles or the bbox sooner. The coarser contour costs precision at the coast on the web page (no outward growth there) and a bit more data on the plugin side (which grows the simplified contour by its tolerance); the "précis" mode remains selectable for those who want to try the full boundary
- Not yet validated at exactly this value: it is a cautious interpolation between a known-good and a known-bad request, not a measured limit

## 3.5.0 - 2026-10-03 [EXPERIMENTAL]
- Fix a real-world `HTTP 500` on large, complex extents: the extraction of three tables over the Guadeloupe département (administrative boundary, 33 parts, ~103 000 vertices) produced a ~6.8 MB request — the boundary is copied into the spatial filter of *every* table (and every predicate) — which the service rejected, while the same extraction with a bounding box went through (confirmed by the reporter). Nothing in the service documents a size limit: the 1 MB budget used below is a deliberately cautious value, not a known threshold
- The filter geometry is now fitted to a vertex budget (1 MB ÷ tables × predicates × ~22 bytes per vertex, bounded to 100–50 000 vertices), from the most faithful to the lightest option: precise boundary if it fits; else Douglas-Peucker simplification with a growing tolerance (10, 25, 50, 100, 250 m); else bounding rectangles (one per group of nearby parts, merged when the union wastes at most twice the area); else a single bbox. Measured on the real Guadeloupe boundary: 6.2–6.5 MB → ~0.55 MB (3 tables, simplified at 10 m), and ~0.6 MB with 59 tables (simplified at 250 m)
- Plugin: the simplified boundary is simplified part by part, then grown by the same tolerance (mitre join), so it still covers the original extent — measured residue on the Guadeloupe at 10 m: 192 m² out of ~1 600 km². A first attempt that simplified the whole geometry at once silently dropped 5 of the 33 parts (small islands), caught by a coverage check and fixed. Rectangles and bbox are supersets by construction; "clip to extent" removes the excess after download. Web: plain Douglas-Peucker without the outward growth (no geometry library in the page), so the contour can be trimmed by up to the tolerance at the coast — documented, and the "precise" and "rectangles" modes remain selectable
- New "Contour envoyé au serveur" choice (plugin and web): automatic (default), precise without simplification, bounding rectangles, single bbox. The request summary states what is actually sent (e.g. "contour simplifié à 10 m (8 944 sommets au lieu de 102 695)")
- WKT coordinates are now written with 6 decimals in degrees (~10 cm) or 2 in metres (1 cm) instead of 17 (plugin, `asWkt()` default) or 7 (web) significant decimals
- New `gpf_extraction/core/extent_fit.py` and `web/js/extent-fit.js`, with 10 QGIS tests (`tests/qgis/test_extent_fit.py`) and 12 Node tests (`web/tests/extent-fit.test.mjs`). Not yet exercised against the live service: the fix is verified on request size and geometry coverage, not on an actual accepted job

## 3.4.7 - 2026-09-30 [EXPERIMENTAL]
- Selecting a commune, département, région or preset in the administrative search now zooms the map to it in the background (the dialog keeps focus) — an immediate visual check, handy for homonyms or to confirm a DOM/mainland preset before launching a long extraction
- Fixed a real bug found while testing this live: zooming straight to the target's bounding box, reprojected into whatever CRS the canvas happens to use, produced nonsensical coordinates for an overseas département when the canvas CRS is only defined for mainland France (e.g. Lambert-93 — its own declared area of use doesn't cover the DOM). Now skipped silently in that case (checked against the CRS's own area of use) rather than sending the canvas somewhere meaningless; verified fixed for that exact combination, and unaffected for a canvas CRS valid everywhere (EPSG:4326) or an in-bounds mainland target

## 3.4.6 - 2026-09-30 [EXPERIMENTAL]
- Clarified the extent summary label ("Emprise (EPSG:4326): xmin, ymin → xmax, ymax"): it always shows the bounding box, even when the actual extent has a precise boundary (administrative search or a project layer). Verified live that the actual spatial filter sent to the server already used the full boundary in that case (`ST_GeomFromText`, not `ST_MakeEnvelope`) — only the label made it look like just the rectangle was used. The label now says so explicitly when a precise boundary is in play, and is left unchanged for a hand-drawn BBox, where the rectangle genuinely is the extent used

## 3.4.5 - 2026-09-30 [EXPERIMENTAL]
- Administrative search now uses the Géoplateforme's own geocoding API (`index=poi&category=administratif&returntruegeometry=true`) instead of the raw ADMIN EXPRESS WFS added in 3.4.4 (three separate queries, one per administrative level, sorted by hand): this API searches commune/département/région in a single call with its own relevance ranking, and can return the actual boundary on request instead of just a representative point — a better fit for this kind of interactive search, raised right after 3.4.4 shipped
- Verified live before switching: département and région search (Rhône, Bretagne, ...), homonym communes correctly disambiguated by département code, apostrophes in names ("Saint-Jean-d'Angély", "L'Île-Rousse"), and a no-match query handled cleanly. Presets (mainland France, each overseas département) are unchanged, still fetched directly from the WFS by INSEE code — no relevance ranking needed there, no ambiguity to resolve

## 3.4.4 - 2026-09-30 [EXPERIMENTAL]
- Replaced `geo.api.gouv.fr` (used for administrative search) with the Géoplateforme's own WFS (ADMIN EXPRESS, `LIMITES_ADMINISTRATIVES_EXPRESS.LATEST`): `geo.api.gouv.fr` had stopped returning a boundary for départements and régions at all (only communes still worked, since 3.4.3's presets worked around it). This WFS fixes département/région search entirely, and also gives the overseas département presets their real boundary instead of a fallback rectangle — mainland France stays a fixed bounding box, since no single "country" entity exists at this level
- Checked live before switching: response time is unaffected by a leading wildcard in the name filter at this table size (administrative boundaries — tens of thousands of rows for communes, far fewer for départements/régions), CQL special characters (apostrophes in names like "Saint-Jean-d'Angély") are escaped correctly, and a dedicated autocomplete/geocoding endpoint on the Géoplateforme was evaluated and ruled out for this specific need — it only ever returns a point, never the polygon this feature requires to build a spatial filter

## 3.4.3 - 2026-09-30 [EXPERIMENTAL]
- Diagnosed a real-world report of an unreadable downloaded GeoPackage (10-table hydrography extraction, mainland France, merged into one file): the file turned out well-formed but entirely empty (not a single layer registered), despite the server reporting every relation as `SUCCESS` in about 3 seconds — far too fast for genuine nationwide processing across 10 tables. Replaying the exact same request live through the actual dialog right after succeeded normally (~40 minutes, 6.9 GB of real data), so this is treated as an intermittent service-side issue, not reproducible on demand, rather than a plugin bug
- Fixed a real, definite bug found in the same investigation: forgetting a job ("Oublier"), or cancelling one from its monitor window, didn't actually stick — the next "Importer les jobs du serveur" silently brought it right back, because only the currently-tracked job list was checked against, not what had been explicitly dismissed before. A separate, persistent list of dismissed job ids is now checked too
- Added a hard-to-miss warning (not just a report line easy to miss) when a job completes with the server reporting success but the downloaded GeoPackage ends up with zero usable layers after removing empty ones — the exact situation above, now surfaced clearly instead of silently leaving the user with a hollow file
- New extent presets: mainland France and each of the five overseas départements (Guadeloupe, Martinique, Guyane, La Réunion, Mayotte), shown as soon as the administrative search field is left empty. Motivated directly by the investigation above: `geo.api.gouv.fr` (used for administrative extents) turns out to no longer return a boundary (`contour`) for départements or régions at all — only communes still work, regardless of the query parameters tried — and manually drawing a country-scale BBox is exactly the kind of imprecise, easy-to-get-wrong input this aims to avoid. These presets are bounding boxes (with a deliberate margin), not precise coastlines. Picking an overseas département now also warns if the selected product's title explicitly excludes DOM (e.g. "France entière (hors DOM)", as declared for BDFORET®) — a naming-convention heuristic, not an actual availability check, since none is exposed by the API

## 3.4.2 - 2026-09-25 [EXPERIMENTAL]
- Fix: closing QGIS always warned that "all jobs are still running", because the check counted every tracked job without a downloaded result (including jobs already finished, failed or cancelled on the server). Jobs live on the server and are found again on next start, so nothing is lost by closing QGIS: the confirmation is now only asked when a result download is actually in progress (it would be interrupted), with "No" as the default answer

## 3.4.1 - 2026-09-25 [EXPERIMENTAL]
- Fix: every extraction was rejected with `HTTP 400` ("Erreur indéterminée dans le JSON") since the service started declaring a new output, `jobName` ("Nom du job d'extraction"): the plugin requested every declared output with an empty value, and the service refuses it for this one. `jobName` is no longer requested (the job is created normally without it; verified live)
- Errors returned by the service are now shown in a dialog with the request sent and the response received, as selectable text with a "Copier" button, so a rejected request can be replayed or reported as is (the authentication token is never shown)
- History of a server-side behaviour seen on 2026-09-01: with `append` (merge into one file) enabled, the service answered `HTTP 500` from 59 tables (BD TOPO® all themes) while 58 went through, whichever table was excluded. It was no longer reproducible on 2026-09-25 (59 merged tables accepted). The plugin blocks nothing upfront; on a 500 with merging enabled, the error dialog adds a hint pointing at this earlier observation

## 3.4.0 - 2026-09-01 [EXPERIMENTAL]
- Choose the output projection (`srs`) from a dropdown, pre-filled with the stored data's native projection (pre-selected) plus a few common ones (EPSG:4326, EPSG:2154, EPSG:3857, EPSG:4171), editable for any other `EPSG:xxxx` code
- New extent mode: a polygon layer from the project (all its features, or only the selected ones — several are merged into a single extent geometry), alongside the existing BBox and administrative-area modes
- Replace the hardcoded `ST_Intersects` spatial filter with a choice of any combination of predicates — Intersects, Contains, Within, Disjoint, Touches, Crosses, Overlaps, Equals — checked via checkboxes and combined with OR (at least one always stays checked)
- Name the downloaded GeoPackage instead of always keeping the server's name (`data.gpkg`); when the server produces one file per table, each gets the table name appended
- New option to clip downloaded features to the exact extent geometry client-side after download (`native:clip`, off by default), instead of getting the full geometry of every feature that merely crosses the extent — the downloaded file on disk keeps the untrimmed geometries, only the layer added to the project is clipped. Checked live against the real API first: server-side clipping via an `ST_Intersection` expression in the `attributes` input is rejected (`HTTP 400`, not a documented column name), confirming this has to be a client-side, post-download step
- Fix a real bug found through live end-to-end testing: the spatial filter's geometry was being reprojected to the *chosen output projection* instead of the stored data's *native* projection — since the filter (`filters`, a raw PostGIS WHERE clause evaluated against the source table) and the output reprojection (`srs`) are two independent, unrelated parameters of the API, sending the filter in a different projection than the source data's own silently returned zero features whenever they differed, with no error from the server
- Fix a related bug in the same testing pass: the output-projection dropdown's selected value wasn't actually reaching the request body when chosen from the list after a prior free-text entry (or vice versa) — an editable `QComboBox`'s cached selection doesn't always follow `setCurrentText`/manual list selection, so the wrong (stale) projection could be sent to the server without any visible sign in the UI. Both fixes were confirmed by rerunning the exact same live job that first exposed them

## 3.3.1 - 2026-08-19 [EXPERIMENTAL]
- Preload the CSW metadata catalog in the background (`QgsTask`, non-blocking) as soon as the extraction dialog opens, instead of only on demand. The extraction job itself typically takes several minutes server-side, so by the time a style lookup is actually needed (after the result downloads), the catalog is normally already warm — hiding the ~30 second one-time cost entirely instead of just making it a one-time-per-session cost (3.3.0). Best-effort: a failed background prefetch (e.g. no network at that moment) has no consequence, the lookup simply falls back to loading on demand as before. Verified live: the task runs without blocking QGIS (confirmed responsive throughout), and lookups are instant once it completes.
- Substantially expand the "known limitations" documentation (both READMEs) on CSW-based style discovery, now presented as a clearly flagged workaround rather than a minor caveat, with concrete figures from real-world testing on BD TOPO®: 34 of its 59 tables have no published style at all, 11 of the 36 SLD files in the IGN package match none of those tables, at least 4 distinct naming inconsistencies had to be fixed one by one (a typo, two missing French articles, and a genuine false positive), and the CSW catalog's server-side full-text search consistently fails, forcing a full-catalog client-side filter. Restates the need for a dedicated SLD-discovery service tied to the extraction service itself.
