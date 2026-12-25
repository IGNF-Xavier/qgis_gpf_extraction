#! python3  # noqa: E265

"""Traitement « Récupérer le résultat d'un job » : attend la fin s'il le faut, télécharge, retire les
couches vides, découpe et ajoute au projet. La fenêtre du plugin passe par lui quand un job se
termine et dans « Jobs en cours ».
"""

from __future__ import annotations

from typing import Optional

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsProcessingOutputBoolean,
    QgsProcessingOutputString,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterFolderDestination,
    QgsProcessingParameterNumber,
    QgsProcessingParameterString,
)

from gpf_extraction.core.exceptions import ApiRequestError
from gpf_extraction.core.i18n import tr
from gpf_extraction.core.job_registry import JobRegistry
from gpf_extraction.processing import common


class RetrieveAlgorithm(common.GpfAlgorithm):
    def name(self) -> str:
        return "retrieve"

    def displayName(self) -> str:
        return tr("Récupérer le résultat d'un job")

    def shortHelpString(self) -> str:
        return tr(
            "Télécharge le résultat d'un job d'extraction, en attendant sa fin s'il tourne encore "
            "(annuler arrête l'attente, pas le job).<br><br>"
            "Pour un job lancé depuis ce poste, le dossier, le nom des fichiers et la zone de découpage "
            "laissés vides sont ceux choisis à son lancement."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterString("JOB_ID", tr("Identifiant du job")))
        self.addParameter(
            QgsProcessingParameterFolderDestination("OUTPUT_FOLDER", tr("Dossier de résultat"), optional=True)
        )
        self.addParameter(
            QgsProcessingParameterBoolean("LOAD_RESULTS", tr("Ajouter le résultat au projet"), defaultValue=True)
        )
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                "CLIP_ZONE", tr("Découper le résultat sur cette zone"), [common._POLYGONS], optional=True
            )
        )
        common.advanced(
            self,
            QgsProcessingParameterBoolean(
                "CLIP_AS_LAUNCHED", tr("Sans zone : découper comme demandé au lancement"), defaultValue=True
            ),
        )
        common.advanced(self, QgsProcessingParameterString("GPKG_NAME", tr("Nom des fichiers"), optional=True))
        common.advanced(
            self, QgsProcessingParameterString("SOURCE_NAME", tr("Nom du produit (pour les styles)"), optional=True)
        )
        common.advanced(
            self,
            QgsProcessingParameterNumber(
                "REQUESTED_TABLES", tr("Nombre de tables demandées (pour le rapport)"), defaultValue=0, minValue=0
            ),
        )
        self.addOutput(QgsProcessingOutputString("FILES", tr("Fichiers téléchargés")))
        self.addOutput(QgsProcessingOutputString("REPORT", tr("Rapport")))
        self.addOutput(QgsProcessingOutputBoolean("EMPTY", tr("Résultat vide")))

    def processAlgorithm(self, parameters, context, feedback):
        self._to_load = []
        client = common.client_for(feedback)
        job_id = self.parameterAsString(parameters, "JOB_ID", context).strip()
        tracked = JobRegistry.get_job(job_id)

        job = getattr(feedback, "job", None)  # la fenêtre connaît déjà le statut
        if job is None:
            try:
                job = client.get_job(job_id)
            except (ApiRequestError, ConnectionError) as exc:
                common.fail(feedback, tr("Job introuvable : {}").format(exc), exc)
            job = common.wait_for_job(client, job, feedback)
            if job is None:
                common.fail(feedback, tr("Attente annulée : le job {} continue sur le serveur.").format(job_id))
        common.check_success(client, job, feedback)

        # Valeurs choisies au lancement, pour un job suivi sur ce poste
        folder = self.parameterAsString(parameters, "OUTPUT_FOLDER", context)
        if not folder or folder == "TEMPORARY_OUTPUT":
            folder = tracked.output_dir if tracked else ""
        requested = self.parameterAsInt(parameters, "REQUESTED_TABLES", context)
        result = common.retrieve(
            client, job_id, folder, requested or (tracked.requested_tables if tracked else 0), feedback
        )

        paths = result.paths
        gpkg_name = self.parameterAsString(parameters, "GPKG_NAME", context).strip()
        if not gpkg_name and tracked:
            gpkg_name = tracked.gpkg_name
        if gpkg_name:
            from gpf_extraction.gui.job_result_loader import apply_gpkg_name

            data = [p for p in paths if p.suffix.lower() != ".json"]
            paths = apply_gpkg_name(data, gpkg_name, feedback.pushInfo) + [p for p in paths if p not in data]

        clip_wkt, clip_crs = self._clip(parameters, context, tracked)
        source_name = self.parameterAsString(parameters, "SOURCE_NAME", context).strip()
        self._to_load = [
            common.ToLoad(
                paths=paths,
                source_name=source_name or (tracked.product_name if tracked else ""),
                add_to_project=self.parameterAsBool(parameters, "LOAD_RESULTS", context),
                clip_wkt=clip_wkt,
                clip_crs=clip_crs,
            )
        ]
        return {
            "OUTPUT_FOLDER": str(result.folder),
            "FILES": ";".join(str(p) for p in paths),
            "REPORT": result.report,
            "EMPTY": result.empty,
        }

    def _clip(self, parameters, context, tracked) -> tuple:
        source = self.parameterAsSource(parameters, "CLIP_ZONE", context)
        if source is not None:
            working = QgsCoordinateReferenceSystem("EPSG:4326")
            geometry, _count = common.source_geometry(source, working, context)
            return geometry.asWkt(), "EPSG:4326"
        if tracked and tracked.clip_to_extent and self.parameterAsBool(parameters, "CLIP_AS_LAUNCHED", context):
            return tracked.extent_wkt, tracked.extent_crs or "EPSG:4326"
        return "", "EPSG:4326"

    def postProcessAlgorithm(self, context, feedback):
        """Ajoute les fichiers au projet : QGIS appelle cette étape dans le fil principal."""
        items, self._to_load = getattr(self, "_to_load", []), []
        common.load(items, context, feedback)
        return {}


def retrieve_parameters(
    job_id: str,
    folder: str,
    add_to_project: bool,
    source_name: str = "",
    requested_tables: int = 0,
    gpkg_name: str = "",
    clip_wkt: str = "",
    clip_crs: str = "",
) -> dict:
    """Paramètres du traitement tels que la fenêtre les lui passe."""
    parameters = {
        "JOB_ID": job_id,
        "OUTPUT_FOLDER": folder,
        "LOAD_RESULTS": add_to_project,
        "SOURCE_NAME": source_name,
        "REQUESTED_TABLES": requested_tables,
        "GPKG_NAME": gpkg_name,
        "CLIP_AS_LAUNCHED": False,  # la fenêtre dit elle-même s'il faut découper
    }
    zone: Optional[object] = common.zone_layer(clip_wkt, clip_crs) if clip_wkt else None
    if zone is not None:
        parameters["CLIP_ZONE"] = zone
    return parameters
