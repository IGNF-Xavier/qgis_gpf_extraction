#! python3  # noqa: E265

"""Ce que partagent les traitements, et la fenêtre quand elle les lance : compte connecté, requête
d'extraction, lancement, attente, récupération du résultat et ajout au projet.

La fenêtre lance « Lancer une extraction » puis « Récupérer le résultat d'un job » : le code qui
parle au service est donc le même dans la fenêtre, la Boîte à outils et les modèles.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsFeatureRequest,
    QgsGeometry,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingContext,
    QgsProcessingException,
    QgsProcessingFeedback,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterCrs,
    QgsProcessingParameterDefinition,
    QgsProcessingParameterEnum,
    QgsProcessingParameterExtent,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterString,
    QgsProject,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QEventLoop, QTimer

from gpf_extraction.core.exceptions import ApiRequestError, JobFailedError
from gpf_extraction.core.extent_fit import FIT_AUTO, FIT_BBOX, FIT_ENVELOPES, FIT_PRECISE
from gpf_extraction.core.extraction_api_client import ExtractionApiClient
from gpf_extraction.core.gpkg_merge import build_generation_report, count_layers, remove_empty_layers
from gpf_extraction.core.i18n import tr
from gpf_extraction.core.job_log import one_entry_per_line, redact_secrets
from gpf_extraction.core.job_registry import JobRegistry, TrackedJob
from gpf_extraction.core.models import JobStatus
from gpf_extraction.core.predicates import DEFAULT_PREDICATES
from gpf_extraction.core.products import resolve_product
from gpf_extraction.core.relations import (
    PREDICATE_SQL,
    build_relations,
    compute_fit,
    extent_sql_expression,
    filter_budget_bytes,
    other_bytes,
)
from gpf_extraction.core.stored_data import StoredDataClient
from gpf_extraction.toolbelt import PlgLogger
from gpf_extraction.toolbelt.preferences import PlgOptionsManager

_MULTILAYER_FORMATS = ("GPKG", "PGDUMP")
_WORKING_CRS = "EPSG:4326"

try:  # QGIS ≥ 3.36
    _ADVANCED = Qgis.ProcessingParameterFlag.Advanced
except AttributeError:
    _ADVANCED = QgsProcessingParameterDefinition.FlagAdvanced
try:
    _POLYGONS = QgsProcessing.SourceType.TypeVectorPolygon
except AttributeError:
    _POLYGONS = QgsProcessing.TypeVectorPolygon

PREDICATES = list(PREDICATE_SQL)
FIT_MODES = [FIT_AUTO, FIT_PRECISE, FIT_ENVELOPES, FIT_BBOX]


class StageError(Exception):
    """Échec de la récupération d'un résultat ; `stage` dit à quelle étape."""

    def __init__(self, stage: str, message: str, log: str = ""):
        super().__init__(message)
        self.stage = stage  # "results", "nofile" ou "download"
        self.log = log


class GuiFeedback(QgsProcessingFeedback):
    """Retour d'un traitement lancé par la fenêtre : porte son client, renvoie le journal à la
    fenêtre et garde l'erreur d'origine (avec la réponse du service)."""

    def __init__(self, client=None, log: Optional[Callable[[str], None]] = None, parent=None, job=None):
        super().__init__(False)
        self.client = client
        self.parent_widget = parent
        self.job: Optional[JobStatus] = job
        self.error: Optional[Exception] = None
        self._log = log or (lambda _message: None)

    def pushInfo(self, info: str) -> None:
        self._log(info)

    def pushWarning(self, warning: str) -> None:
        self._log(warning)

    def reportError(self, error: str, fatalError: bool = False) -> None:
        if self.error is None:  # sinon la fenêtre affiche elle-même l'erreur d'origine
            self._log(error)


def run_algorithm(
    algorithm: QgsProcessingAlgorithm, parameters: dict, feedback: GuiFeedback, project: Optional[QgsProject] = None
) -> dict:
    """Lance un traitement depuis la fenêtre, dans le fil principal ; lève l'erreur d'origine."""
    context = QgsProcessingContext()
    context.setProject(project or QgsProject.instance())
    results, ok = algorithm.run(parameters, context, feedback)
    if not ok:
        raise feedback.error or QgsProcessingException(tr("Le traitement a échoué : voir le journal des messages."))
    return results


def fail(feedback, message: str, error: Optional[Exception] = None) -> None:
    """Arrête le traitement, en confiant l'erreur d'origine à la fenêtre si c'est elle qui l'a lancé."""
    if isinstance(feedback, GuiFeedback):
        feedback.error = error or QgsProcessingException(message)
    raise QgsProcessingException(message) from error


def client_for(feedback) -> ExtractionApiClient:
    """Le client de la fenêtre, sinon celui du compte connecté dans le plugin."""
    client = getattr(feedback, "client", None)
    if client is not None:
        return client
    auth_id = PlgOptionsManager.connected_auth_id()
    if not auth_id:
        raise QgsProcessingException(
            tr("Pas de compte connecté : ouvrez la fenêtre du plugin et connectez-vous d'abord.")
        )
    return ExtractionApiClient(authcfg=auth_id, api_base=PlgOptionsManager.get_plg_settings().api_base)


def poll_interval() -> int:
    return max(5, int(PlgOptionsManager.get_plg_settings().status_check_sleep or 15))


def advanced(algorithm: QgsProcessingAlgorithm, parameter: QgsProcessingParameterDefinition) -> None:
    parameter.setFlags(parameter.flags() | _ADVANCED)
    algorithm.addParameter(parameter)


def zone_layer(wkt: str, crs: str) -> QgsVectorLayer:
    """Couche en mémoire portant une zone connue par son texte WKT."""
    geometry = QgsGeometry.fromWkt(wkt)
    geometry.convertToMultiType()
    layer = QgsVectorLayer(f"MultiPolygon?crs={crs or _WORKING_CRS}", "emprise", "memory")
    feature = QgsFeature(layer.fields())
    feature.setGeometry(geometry)
    layer.dataProvider().addFeatures([feature])
    layer.updateExtents()
    return layer


def source_geometry(source, target: QgsCoordinateReferenceSystem, context) -> tuple:
    """Union des entités d'une source, reprojetée : (géométrie, nombre d'entités)."""
    geometries = [f.geometry() for f in source.getFeatures(QgsFeatureRequest()) if f.hasGeometry()]
    if not geometries:
        raise QgsProcessingException(tr("La zone ne contient aucune entité (ou aucune n'est sélectionnée)."))
    merged = QgsGeometry.unaryUnion(geometries)
    if merged is None or merged.isNull() or merged.isEmpty():
        merged = QgsGeometry.collectGeometry(geometries)
    if source.sourceCrs().isValid() and source.sourceCrs() != target:
        merged.transform(QgsCoordinateTransform(source.sourceCrs(), target, context.transformContext()))
    return merged, len(geometries)


# ----------------------------------------------------------------------
# Requête d'extraction
# ----------------------------------------------------------------------
def add_request_parameters(algorithm: QgsProcessingAlgorithm) -> None:
    """Paramètres qui décrivent une extraction (produit, tables, zone, format, filtres)."""
    algorithm.addParameter(QgsProcessingParameterString("PROCESS_ID", tr("Produit (nom ou identifiant)")))
    algorithm.addParameter(
        QgsProcessingParameterString(
            "TABLES", tr("Tables (séparées par des virgules ; vide = toutes)"), optional=True
        )
    )
    algorithm.addParameter(
        QgsProcessingParameterFeatureSource("ZONE", tr("Zone (polygones)"), [_POLYGONS], optional=True)
    )
    algorithm.addParameter(QgsProcessingParameterExtent("EXTENT", tr("Emprise (si pas de zone)"), optional=True))
    algorithm.addParameter(QgsProcessingParameterString("FORMAT", tr("Format"), defaultValue="GPKG"))
    algorithm.addParameter(
        QgsProcessingParameterBoolean("MERGE", tr("Toutes les tables dans un seul fichier (GPKG, PGDUMP)"), defaultValue=True)
    )
    algorithm.addParameter(
        QgsProcessingParameterCrs("SRS", tr("Projection du résultat (vide = celle de la donnée)"), optional=True)
    )
    advanced(
        algorithm,
        QgsProcessingParameterString(
            "COLUMNS", tr("Colonnes à garder (une table par ligne : « table: colonne1, colonne2 »)"),
            multiLine=True, optional=True,
        ),
    )
    advanced(
        algorithm,
        QgsProcessingParameterString(
            "FILTERS", tr("Filtres (une table par ligne : « table: expression QGIS »)"), multiLine=True, optional=True
        ),
    )
    advanced(
        algorithm,
        QgsProcessingParameterEnum(
            "PREDICATES", tr("Relation entre les objets et la zone"), options=PREDICATES,
            allowMultiple=True, defaultValue=[PREDICATES.index(DEFAULT_PREDICATES[0])], optional=True,
        ),
    )
    advanced(
        algorithm,
        QgsProcessingParameterEnum(
            "CONTOUR", tr("Contour envoyé au service"),
            options=[tr("Automatique"), tr("Précis"), tr("Rectangles par polygone"), tr("Rectangle englobant")],
            defaultValue=0,
        ),
    )
    advanced(algorithm, QgsProcessingParameterString("JOB_NAME", tr("Nom de l'extraction"), optional=True))


def table_lines(text: str, available: dict) -> dict:
    """Lit « table: valeur », une table par ligne ; refuse une table inconnue."""
    values: dict = {}
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        name, separator, value = line.partition(":")
        name = name.strip()
        if not separator or not value.strip():
            raise QgsProcessingException(tr("Ligne illisible (attendu « table: valeur ») : {}").format(line))
        if name not in available:
            raise QgsProcessingException(tr("Table(s) inconnue(s) : {}").format(name))
        values[name] = value.strip()
    return values


@dataclass
class Request:
    """Extraction à lancer ; `body_for(tables)` construit le corps envoyé pour ces tables."""

    process_id: str
    title: str
    source_name: str
    tables: list
    body_for: Callable[[list], dict]
    extent_wkt: str
    job_name: str


def build_request(algorithm, parameters, context, feedback, client) -> Request:
    query = algorithm.parameterAsString(parameters, "PROCESS_ID", context).strip()
    try:
        product, candidates = resolve_product(client.list_processes(), query)
        if product is None:
            listed = "\n".join(f"- {p.title} ({p.id})" for p in candidates)
            fail(feedback, tr("« {} » ne désigne pas un seul produit. Précisez parmi :\n{}").format(query, listed))
        process = client.get_process(product.id)
    except ApiRequestError as exc:
        fail(feedback, tr("Produit « {} » introuvable : {}").format(query, exc), exc)
    if not process.described_by_url:
        fail(feedback, tr("Ce processus ne décrit pas ses tables : utilisez la fenêtre du plugin."))
    stored = StoredDataClient(authcfg=client.authcfg).get(process.described_by_url)
    feedback.pushInfo(tr("Produit : {} ({})").format(process.title, stored.srs or "SRS ?"))

    # -- Tables, colonnes et filtres -----------------------------------
    by_name = {t.name: t for t in stored.tables}
    wanted = [n.strip() for n in algorithm.parameterAsString(parameters, "TABLES", context).split(",") if n.strip()]
    unknown = [n for n in wanted if n not in by_name]
    if unknown:
        fail(feedback, tr("Table(s) inconnue(s) : {}").format(", ".join(unknown)))
    tables = [by_name[n] for n in wanted] if wanted else [t for t in stored.tables if t.geometry_attribute]
    if not tables:
        fail(feedback, tr("Aucune table à extraire."))

    options: dict = {}
    selected = {t.name for t in tables}
    for name, value in table_lines(algorithm.parameterAsString(parameters, "COLUMNS", context), by_name).items():
        columns = [c.strip() for c in value.split(",") if c.strip()]
        missing = [c for c in columns if c not in by_name[name].attributes]
        if missing:
            fail(feedback, tr("Colonne(s) inconnue(s) dans « {} » : {}").format(name, ", ".join(missing)))
        options.setdefault(name, {})["attributes"] = columns
    for name, value in table_lines(algorithm.parameterAsString(parameters, "FILTERS", context), by_name).items():
        options.setdefault(name, {})["expression"] = value
    outside = sorted(set(options) - selected)
    if outside:
        fail(feedback, tr("Colonnes ou filtre pour une table non demandée : {}").format(", ".join(outside)))

    # -- Zone, dans le SRS natif (le filtre est évalué sur la donnée stockée) --
    native = (stored.srs or _WORKING_CRS).strip()
    srid = int(native.rsplit(":", 1)[-1]) if native.rsplit(":", 1)[-1].isdigit() else 4326
    target = QgsCoordinateReferenceSystem(native)
    geometry, rectangle, label = None, None, ""
    source = algorithm.parameterAsSource(parameters, "ZONE", context)
    if source is not None:
        geometry, count = source_geometry(source, target, context)
        rectangle, label = geometry.boundingBox(), tr("{} entité(s)").format(count)
    elif parameters.get("EXTENT"):
        extent = algorithm.parameterAsExtent(parameters, "EXTENT", context, target)
        if not extent.isNull() and extent.width() > 0 and extent.height() > 0:
            rectangle, label = extent, tr("rectangle")
    if rectangle is None:
        fail(feedback, tr("Choisissez une zone ou une emprise : sans emprise, le service extrairait le produit entier."))

    outline = QgsGeometry(geometry) if geometry is not None else QgsGeometry.fromRect(rectangle)
    working = QgsCoordinateReferenceSystem(_WORKING_CRS)
    if target.isValid() and target != working:
        outline.transform(QgsCoordinateTransform(target, working, context.transformContext()))

    predicates = [PREDICATES[i] for i in algorithm.parameterAsEnums(parameters, "PREDICATES", context)]
    predicates = predicates or list(DEFAULT_PREDICATES)
    mode = FIT_MODES[algorithm.parameterAsEnum(parameters, "CONTOUR", context)]
    output_format = algorithm.parameterAsString(parameters, "FORMAT", context).strip() or "GPKG"
    output_crs = algorithm.parameterAsCrs(parameters, "SRS", context)
    merge = algorithm.parameterAsBool(parameters, "MERGE", context)

    def body_for(subset: list) -> dict:
        fit = None
        if geometry is not None:
            budget = filter_budget_bytes(len(subset), predicates, other_bytes(subset, options))
            fit = compute_fit(geometry, srid, mode, budget)
            message = tr("Emprise ({}) envoyée : {}").format(label, fit.describe())
            (feedback.pushInfo if fit.kind == FIT_PRECISE else feedback.pushWarning)(message)
        try:
            relations = build_relations(
                subset, extent_sql_expression(fit, rectangle, srid), predicates, options
            )
        except ValueError as exc:
            fail(feedback, tr("Filtre invalide : {}").format(exc))
        inputs = {
            "relations": relations,
            "format": output_format,
            "srs": output_crs.authid() if output_crs.isValid() else native,
        }
        if output_format.upper() in _MULTILAYER_FORMATS:
            inputs["append"] = merge
        outputs = {output_id: {} for output_id in process.output_ids if output_id != "jobName"}
        return {"inputs": inputs, "outputs": outputs}

    return Request(
        process_id=product.id,
        title=process.title,
        source_name=stored.name or process.title,
        tables=tables,
        body_for=body_for,
        extent_wkt=outline.asWkt(),
        job_name=algorithm.parameterAsString(parameters, "JOB_NAME", context).strip(),
    )


# ----------------------------------------------------------------------
# Lancement, attente, résultat
# ----------------------------------------------------------------------
def launch(client, process_id: str, body: dict, job_name: str, feedback) -> JobStatus:
    try:
        job = client.execute_named(process_id, body, job_name)
    except (ApiRequestError, ConnectionError) as exc:
        refused(body, exc, feedback)
    feedback.pushInfo(tr("Job lancé : {}").format(job.job_id))
    return job


def refused(body: dict, exc: Exception, feedback) -> None:
    """Arrête le traitement sur un lancement refusé, avec la piste correspondant au code HTTP."""
    from gpf_extraction.core.api_errors import error_hint

    inputs = body.get("inputs", {})
    relations = inputs.get("relations")
    hint = error_hint(
        getattr(exc, "status_code", None),
        merge=inputs.get("append") is True,
        tables=len(relations) if isinstance(relations, dict) else 0,
    )
    fail(feedback, f"{exc}\n{hint}".strip(), exc)


def track(job: JobStatus, request: Request, **details) -> None:
    """Inscrit le job dans « Jobs en cours », pour le retrouver même si QGIS est fermé."""
    JobRegistry.add_job(
        TrackedJob(
            job_id=job.job_id,
            process_id=request.process_id,
            process_title=request.title,
            extent_wkt=request.extent_wkt,
            extent_crs=_WORKING_CRS,
            comment=request.job_name,
            last_known_status=job.status,
            **details,
        )
    )


def _pause(seconds: float, feedback) -> bool:
    """Attend sans figer QGIS ; False si l'utilisateur a annulé entre-temps."""
    remaining = seconds
    while remaining > 0:
        if feedback.isCanceled():
            return False
        loop = QEventLoop()
        QTimer.singleShot(int(min(1, remaining) * 1000), loop.quit)
        loop.exec()
        remaining -= 1
    return not feedback.isCanceled()


def wait_for_job(client, job: JobStatus, feedback) -> Optional[JobStatus]:
    """Attend la fin du job ; None si l'utilisateur annule (le job, lui, n'est pas touché ici)."""
    interval = poll_interval()
    while not (job.is_successful or job.is_failed):
        if not _pause(interval, feedback):
            return None
        try:
            job = client.get_job(job.job_id)
        except (ApiRequestError, ConnectionError) as exc:
            feedback.pushWarning(tr("Statut indisponible, nouvel essai : {}").format(exc))
            continue
        JobRegistry.update_job(job.job_id, last_known_status=job.status)
        feedback.pushInfo(tr("Statut : {}").format(job.status))
    return job


def check_success(client, job: JobStatus, feedback) -> None:
    """Arrête le traitement si le job a échoué, après avoir écrit son journal (un job annulé,
    DISMISSED, n'en a pas)."""
    if not job.is_failed:
        return
    if job.status.upper() == "FAILED":
        try:
            log_text = client.get_job_failure_log(job.job_id)
        except (ApiRequestError, ConnectionError) as exc:
            feedback.pushWarning(tr("Journal du traitement indisponible : {}").format(exc))
        else:
            if log_text:
                feedback.reportError(tr("Journal du traitement :\n{}").format(log_text))
            else:
                feedback.pushInfo(tr("Le service n'a fourni aucun journal pour ce job."))
    fail(feedback, tr("L'extraction a échoué (statut : {}).").format(job.status))


@dataclass
class Retrieved:
    folder: Path
    paths: list
    empty: bool
    report: str


def retrieve(client, job_id: str, folder: str, requested_tables: int, feedback) -> Retrieved:
    """Télécharge le résultat d'un job réussi, retire les couches vides et rend compte."""
    try:
        result = client.get_job_results(job_id)
    except (ApiRequestError, JobFailedError, ConnectionError) as exc:
        log = getattr(exc, "log", "")
        if log:
            feedback.reportError(tr("Journal du traitement :\n{}").format(log))
        fail(feedback, tr("Résultat indisponible : {}").format(exc), StageError("results", str(exc), log))
    if result.logs:
        feedback.pushInfo(redact_secrets(one_entry_per_line(result.logs)))
    if not result.extract_data_href:
        message = tr("Aucun fichier de résultat renvoyé par l'API (voir le résumé : {})").format(
            result.summary_href or "-"
        )
        fail(feedback, message, StageError("nofile", message))

    dest = Path(folder) if folder else Path(tempfile.gettempdir())
    dest.mkdir(parents=True, exist_ok=True)
    feedback.pushInfo(tr("Téléchargement vers {}...").format(dest))
    try:
        paths = client.download_all_results(result.extract_data_href, dest)
    except (ApiRequestError, ConnectionError) as exc:
        fail(feedback, tr("Échec du téléchargement : {}").format(exc), StageError("download", str(exc)))
    JobRegistry.update_job(job_id, downloaded_path=str(dest))
    for path in paths:
        feedback.pushInfo(tr("Téléchargé : {}").format(path))

    # Compté avant le retrait des couches vides : c'est ce que le serveur a livré, à comparer au
    # nombre de tables demandées.
    data_paths = [p for p in paths if p.suffix.lower() != ".json"]
    delivered = count_layers(data_paths)
    removed = remove_empty_layers(data_paths)
    failures = getattr(client, "last_download_failures", None) or []
    lines, empty = build_generation_report(requested_tables, delivered, removed, failures)
    if lines:
        feedback.pushInfo(tr("Rapport :"))
        for line in lines:
            feedback.pushInfo(f"  {line}")
        PlgLogger().log(
            message="Rapport de génération ({}) :\n{}".format(job_id, "\n".join(lines)),
            log_level=Qgis.MessageLevel.Warning if empty else Qgis.MessageLevel.Info,
        )
    return Retrieved(folder=dest, paths=paths, empty=empty, report="\n".join(lines))


@dataclass
class ToLoad:
    """Ce qui reste à faire dans le fil principal : ajouter au projet, ou seulement découper."""

    paths: list
    source_name: str
    add_to_project: bool
    clip_wkt: str = ""
    clip_crs: str = _WORKING_CRS


def load(items: list, context, feedback) -> None:
    """Ajoute les fichiers au projet. Sans ajout demandé, un découpage passe par un projet
    temporaire : seul le fichier `_decoupe.gpkg` en reste."""
    from gpf_extraction.gui.job_result_loader import add_result_to_project, load_results

    for item in items:
        if item.add_to_project:
            load_results(
                item.paths,
                context.project() or QgsProject.instance(),
                item.source_name,
                log=feedback.pushInfo,
                parent=getattr(feedback, "parent_widget", None),
                clip_wkt=item.clip_wkt,
                clip_crs=item.clip_crs,
            )
        elif item.clip_wkt:
            scratch = QgsProject()
            for path in item.paths:
                if path.suffix.lower() != ".json":
                    add_result_to_project(
                        path, scratch, feedback.pushInfo, clip_wkt=item.clip_wkt, clip_crs=item.clip_crs
                    )


class GpfAlgorithm(QgsProcessingAlgorithm):
    """Base commune des traitements du plugin."""

    def createInstance(self):
        return type(self)()

    def group(self) -> str:
        return ""

    def groupId(self) -> str:
        return ""
