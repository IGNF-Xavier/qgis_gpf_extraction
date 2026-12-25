#! python3  # noqa: E265

"""Algorithme de traitement « Extraire depuis la Géoplateforme ».

Même requête que le dialogue principal (emprise obligatoire, filtre dans le SRS natif de la donnée,
contour ajusté au budget de la requête, colonnes complètes) mais utilisable dans un modèle, en lot
ou depuis la console Python : `processing.run("gpf_extraction:extract", {...})`.

S'exécute en arrière-plan : QGIS ne se fige pas pendant l'attente du job, et un modèle transmet les
erreurs telles quelles. Le client réseau a une instance par fil ; seul l'ajout des couches au projet
se fait dans le fil principal (`postProcessAlgorithm`).
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeatureRequest,
    QgsGeometry,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterCrs,
    QgsProcessingParameterExtent,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterFolderDestination,
    QgsProcessingParameterString,
    QgsProcessingOutputString,
    QgsProject,
)
from qgis.PyQt.QtCore import QCoreApplication, QEventLoop, QTimer

from gpf_extraction.core.exceptions import ApiRequestError, JobFailedError
from gpf_extraction.core.extent_fit import FIT_AUTO, FIT_PRECISE
from gpf_extraction.core.extraction_api_client import ExtractionApiClient
from gpf_extraction.core.gpkg_merge import remove_empty_layers
from gpf_extraction.core.predicates import DEFAULT_PREDICATES
from gpf_extraction.core.products import resolve_product
from gpf_extraction.core.relations import (
    build_relations,
    compute_fit,
    extent_sql_expression,
    filter_budget_bytes,
    other_bytes,
)
from gpf_extraction.core.stored_data import StoredDataClient
from gpf_extraction.toolbelt.preferences import PlgOptionsManager

_MULTILAYER_FORMATS = ("GPKG", "PGDUMP")


def _wait(seconds: float, feedback) -> bool:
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


class ExtractAlgorithm(QgsProcessingAlgorithm):
    PROCESS_ID = "PROCESS_ID"
    TABLES = "TABLES"
    ZONE = "ZONE"
    EXTENT = "EXTENT"
    FORMAT = "FORMAT"
    MERGE = "MERGE"
    SRS = "SRS"
    OUTPUT_FOLDER = "OUTPUT_FOLDER"
    LOAD_RESULTS = "LOAD_RESULTS"
    JOB_ID = "JOB_ID"

    def tr(self, message: str) -> str:
        return QCoreApplication.translate(self.__class__.__name__, message)

    def createInstance(self):
        return ExtractAlgorithm()

    def name(self) -> str:
        return "extract"

    def displayName(self) -> str:
        return self.tr("Extraire depuis la Géoplateforme")

    def shortHelpString(self) -> str:
        return self.tr(
            "Lance une extraction sur le service de la Géoplateforme (même compte que le plugin : "
            "connectez-vous d'abord depuis la fenêtre « Extraction Géoplateforme »), attend la fin "
            "du job, puis télécharge le résultat.<br><br>"
            "<b>Produit</b> : une partie de son nom tel que la fenêtre du plugin l'affiche (ex. "
            "BDTOPO_FRA), le millésime le plus récent étant retenu ; l'identifiant du processus est aussi "
            "accepté. Si le nom désigne plusieurs produits, le journal les liste.<br>"
            "<b>Tables</b> : noms séparés par des virgules ; vide = toutes les tables géographiques.<br>"
            "<b>Zone</b> : couche de polygones (l'option « Entités sélectionnées uniquement » est "
            "respectée) ; sinon <b>Emprise</b> rectangulaire. L'une des deux est obligatoire : sans "
            "emprise, le service extrairait le produit entier.<br>"
            "Un contour trop détaillé est simplifié automatiquement pour respecter la taille maximale "
            "d'une requête ; le journal indique ce qui a été envoyé.<br><br>"
            "Un seul job à la fois par compte : attendez la fin d'une extraction en cours."
        )

    def group(self) -> str:
        return ""

    def groupId(self) -> str:
        return ""

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterString(self.PROCESS_ID, self.tr("Produit (nom ou identifiant)")))
        self.addParameter(
            QgsProcessingParameterString(self.TABLES, self.tr("Tables (séparées par des virgules ; vide = toutes)"), optional=True)
        )
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.ZONE, self.tr("Zone (polygones)"), [getattr(QgsProcessing, "TypeVectorPolygon", None) or QgsProcessing.SourceType.TypeVectorPolygon], optional=True
            )
        )
        self.addParameter(QgsProcessingParameterExtent(self.EXTENT, self.tr("Emprise (si pas de zone)"), optional=True))
        self.addParameter(QgsProcessingParameterString(self.FORMAT, self.tr("Format"), defaultValue="GPKG"))
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.MERGE, self.tr("Toutes les tables dans un seul fichier (GPKG, PGDUMP)"), defaultValue=True
            )
        )
        self.addParameter(
            QgsProcessingParameterCrs(self.SRS, self.tr("Projection du résultat (vide = celle de la donnée)"), optional=True)
        )
        self.addParameter(QgsProcessingParameterFolderDestination(self.OUTPUT_FOLDER, self.tr("Dossier de résultat")))
        self.addParameter(
            QgsProcessingParameterBoolean(self.LOAD_RESULTS, self.tr("Ajouter le résultat au projet"), defaultValue=True)
        )
        self.addOutput(QgsProcessingOutputString(self.JOB_ID, self.tr("Identifiant du job")))

    # ------------------------------------------------------------------
    def _zone_geometry(self, parameters, context, target_crs: QgsCoordinateReferenceSystem, feedback):
        """Emprise dans le SRS natif de la donnée : (géométrie ou None, rectangle, libellé)."""
        source = self.parameterAsSource(parameters, self.ZONE, context)
        if source is not None:
            geometries = [f.geometry() for f in source.getFeatures(QgsFeatureRequest()) if f.hasGeometry()]
            if not geometries:
                raise QgsProcessingException(self.tr("La zone ne contient aucune entité (ou aucune n'est sélectionnée)."))
            merged = QgsGeometry.unaryUnion(geometries)
            if merged is None or merged.isNull() or merged.isEmpty():
                merged = QgsGeometry.collectGeometry(geometries)
            if source.sourceCrs().isValid() and source.sourceCrs() != target_crs:
                merged.transform(QgsCoordinateTransform(source.sourceCrs(), target_crs, context.transformContext()))
            return merged, merged.boundingBox(), self.tr("{} entité(s)").format(len(geometries))
        if parameters.get(self.EXTENT):
            rectangle = self.parameterAsExtent(parameters, self.EXTENT, context, target_crs)
            if not rectangle.isNull() and rectangle.width() > 0 and rectangle.height() > 0:
                return None, rectangle, self.tr("rectangle")
        raise QgsProcessingException(
            self.tr("Choisissez une zone ou une emprise : sans emprise, le service extrairait le produit entier.")
        )

    def _report_failure_log(self, client, job, feedback) -> None:
        """Écrit le journal d'un job en échec dans celui du traitement, d'où il peut être copié.
        Un job annulé (DISMISSED) n'en a pas."""
        if job.status.upper() != "FAILED":
            return
        try:
            log_text = client.get_job_failure_log(job.job_id)
        except (ApiRequestError, ConnectionError) as exc:
            feedback.pushWarning(self.tr("Journal du traitement indisponible : {}").format(exc))
            return
        if log_text:
            feedback.reportError(self.tr("Journal du traitement :\n{}").format(log_text))
        else:
            feedback.pushInfo(self.tr("Le service n'a fourni aucun journal pour ce job."))

    def processAlgorithm(self, parameters, context, feedback):
        self._to_load = None
        settings = PlgOptionsManager.get_plg_settings()
        auth_id = PlgOptionsManager.connected_auth_id()
        if not auth_id:
            raise QgsProcessingException(
                self.tr("Pas de compte connecté : ouvrez la fenêtre du plugin et connectez-vous d'abord.")
            )
        client = ExtractionApiClient(authcfg=auth_id, api_base=settings.api_base)
        query = self.parameterAsString(parameters, self.PROCESS_ID, context).strip()

        try:
            product, candidates = resolve_product(client.list_processes(), query)
            if product is None:
                listed = "\n".join(f"- {p.title} ({p.id})" for p in candidates)
                raise QgsProcessingException(
                    self.tr("« {} » ne désigne pas un seul produit. Précisez parmi :\n{}").format(query, listed)
                )
            process_id = product.id
            process = client.get_process(process_id)
        except ApiRequestError as exc:
            raise QgsProcessingException(self.tr("Produit « {} » introuvable : {}").format(query, exc)) from exc
        if not process.described_by_url:
            raise QgsProcessingException(self.tr("Ce processus ne décrit pas ses tables : utilisez la fenêtre du plugin."))
        stored = StoredDataClient(authcfg=auth_id).get(process.described_by_url)
        feedback.pushInfo(self.tr("Produit : {} ({})").format(process.title, stored.srs or "SRS inconnu"))

        # -- Tables ------------------------------------------------------------
        by_name = {t.name: t for t in stored.tables}
        wanted = [n.strip() for n in self.parameterAsString(parameters, self.TABLES, context).split(",") if n.strip()]
        unknown = [n for n in wanted if n not in by_name]
        if unknown:
            raise QgsProcessingException(self.tr("Table(s) inconnue(s) : {}").format(", ".join(unknown)))
        tables = [by_name[n] for n in wanted] if wanted else [t for t in stored.tables if t.geometry_attribute]
        if not tables:
            raise QgsProcessingException(self.tr("Aucune table à extraire."))

        # -- Emprise, dans le SRS natif (le filtre est évalué sur la donnée stockée) --
        native = (stored.srs or "EPSG:4326").strip()
        srid = int(native.rsplit(":", 1)[-1]) if native.rsplit(":", 1)[-1].isdigit() else 4326
        geometry, rectangle, zone_label = self._zone_geometry(
            parameters, context, QgsCoordinateReferenceSystem(native), feedback
        )
        fit = None
        if geometry is not None:
            budget = filter_budget_bytes(len(tables), DEFAULT_PREDICATES, other_bytes(tables))
            fit = compute_fit(geometry, srid, FIT_AUTO, budget)
            message = self.tr("Emprise ({}) envoyée : {}").format(zone_label, fit.describe())
            (feedback.pushInfo if fit.kind == FIT_PRECISE else feedback.pushWarning)(message)
        relations = build_relations(
            tables, extent_sql_expression(fit, rectangle, srid), DEFAULT_PREDICATES
        )

        # -- Corps de requête --------------------------------------------------
        output_format = self.parameterAsString(parameters, self.FORMAT, context).strip() or "GPKG"
        output_crs = self.parameterAsCrs(parameters, self.SRS, context)
        inputs = {
            "relations": relations,
            "format": output_format,
            "srs": output_crs.authid() if output_crs.isValid() else native,
        }
        if output_format.upper() in _MULTILAYER_FORMATS:
            inputs["append"] = self.parameterAsBool(parameters, self.MERGE, context)
        body = {"inputs": inputs, "outputs": {output_id: {} for output_id in process.output_ids if output_id != "jobName"}}

        try:
            job = client.execute(process_id, body)
        except ApiRequestError as exc:
            from gpf_extraction.core.api_errors import error_hint

            hint = error_hint(exc.status_code, merge=inputs.get("append") is True, tables=len(tables))
            raise QgsProcessingException(f"{exc}\n{hint}".strip()) from exc
        feedback.pushInfo(self.tr("Job lancé : {}").format(job.job_id))

        # -- Suivi -------------------------------------------------------------
        interval = max(5, int(settings.status_check_sleep or 15))
        while not (job.is_successful or job.is_failed):
            if not _wait(interval, feedback):
                try:
                    client.delete_job(job.job_id)
                    feedback.pushInfo(self.tr("Job annulé."))
                except (ApiRequestError, ConnectionError) as exc:
                    feedback.reportError(self.tr("Annulation du job impossible : {}").format(exc))
                    feedback.reportError(
                        self.tr(
                            "Le job {} continue sur le serveur : « Importer les jobs du serveur » permet de le suivre."
                        ).format(job.job_id)
                    )
                raise QgsProcessingException(self.tr("Extraction annulée."))
            try:
                job = client.get_job(job.job_id)
            except (ApiRequestError, ConnectionError) as exc:
                feedback.pushWarning(self.tr("Statut indisponible, nouvel essai : {}").format(exc))
                continue
            feedback.pushInfo(self.tr("Statut : {}").format(job.status))
        if job.is_failed:
            self._report_failure_log(client, job, feedback)
            raise QgsProcessingException(self.tr("L'extraction a échoué (statut : {}).").format(job.status))

        # -- Résultat ----------------------------------------------------------
        try:
            result = client.get_job_results(job.job_id)
        except (ApiRequestError, JobFailedError) as exc:
            if getattr(exc, "log", ""):
                feedback.reportError(self.tr("Journal du traitement :\n{}").format(exc.log))
            raise QgsProcessingException(self.tr("Résultat indisponible : {}").format(exc)) from exc
        if not result.extract_data_href:
            raise QgsProcessingException(self.tr("Aucun fichier de résultat renvoyé par le service."))
        folder = self.parameterAsString(parameters, self.OUTPUT_FOLDER, context) or tempfile.gettempdir()
        dest = Path(folder)
        dest.mkdir(parents=True, exist_ok=True)
        paths = client.download_all_results(result.extract_data_href, dest)
        removed = remove_empty_layers(paths)
        for path in paths:
            feedback.pushInfo(self.tr("Téléchargé : {}").format(path))
        if removed:
            feedback.pushInfo(self.tr("Couches vides retirées : {}").format(", ".join(removed)))

        if self.parameterAsBool(parameters, self.LOAD_RESULTS, context):
            self._to_load = (paths, stored.name or process.title)

        return {self.OUTPUT_FOLDER: str(dest), self.JOB_ID: job.job_id}

    def postProcessAlgorithm(self, context, feedback):
        """Ajoute les fichiers téléchargés au projet : QGIS appelle cette étape dans le fil principal."""
        if getattr(self, "_to_load", None):
            from gpf_extraction.gui.job_result_loader import load_results

            paths, source = self._to_load
            self._to_load = None
            load_results(paths, context.project() or QgsProject.instance(), source, log=feedback.pushInfo)
        return {}
