#! python3  # noqa: E265

"""Traitement « Extraire depuis la Géoplateforme » : lance, attend et récupère, en un seul bloc pour
les modèles, le traitement par lot ou la console :
`processing.run("gpf_extraction:extract", {...})`.

S'exécute en arrière-plan : QGIS ne se fige pas pendant l'attente du job, et un modèle transmet les
erreurs telles quelles. Le client réseau a une instance par fil ; seul l'ajout des couches au projet
se fait dans le fil principal (`postProcessAlgorithm`).
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from qgis.core import (
    QgsProcessingOutputString,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterFolderDestination,
    QgsProcessingParameterNumber,
    QgsProcessingParameterString,
)

from gpf_extraction.core.exceptions import ApiRequestError
from gpf_extraction.core.i18n import tr
from gpf_extraction.core.job_batch import split_evenly
from gpf_extraction.core.job_registry import JobRegistry
from gpf_extraction.processing import common

#: Nouveaux essais quand le service n'a pas encore libéré le job du lot précédent (HTTP 429).
BUSY_RETRIES = 20


class ExtractAlgorithm(common.GpfAlgorithm):
    def name(self) -> str:
        return "extract"

    def displayName(self) -> str:
        return tr("Extraire depuis la Géoplateforme")

    def shortHelpString(self) -> str:
        return tr(
            "Lance une extraction sur le service de la Géoplateforme (même compte que le plugin : "
            "connectez-vous d'abord depuis la fenêtre « Extraction Géoplateforme »), attend la fin "
            "du job, puis télécharge le résultat.<br><br>"
            "<b>Produit</b> : une partie de son nom tel que la fenêtre du plugin l'affiche (ex. "
            "BDTOPO_FRA), le millésime le plus récent étant retenu ; l'identifiant du processus est aussi "
            "accepté. Si le nom désigne plusieurs produits, le journal les liste.<br>"
            "<b>Tables</b> : noms séparés par des virgules ; vide = toutes les tables géographiques.<br>"
            "<b>Zone</b> : couche de polygones (l'option « Entités sélectionnées uniquement » est "
            "respectée) ; sinon <b>Emprise</b> rectangulaire. L'une des deux est obligatoire : sans "
            "emprise, le service extrairait le produit entier. « Emprise d'une commune, d'un département "
            "ou d'une région » peut fournir la zone.<br>"
            "Un contour trop détaillé est simplifié automatiquement pour respecter la taille maximale "
            "d'une requête ; le journal indique ce qui a été envoyé.<br>"
            "<b>Paramètres avancés</b> : colonnes, filtres, relation spatiale, nom de l'extraction et "
            "découpage en plusieurs lots.<br><br>"
            "Un seul job à la fois par compte : attendez la fin d'une extraction en cours."
        )

    def initAlgorithm(self, config=None):
        common.add_request_parameters(self)
        self.addParameter(QgsProcessingParameterFolderDestination("OUTPUT_FOLDER", tr("Dossier de résultat")))
        self.addParameter(
            QgsProcessingParameterBoolean("LOAD_RESULTS", tr("Ajouter le résultat au projet"), defaultValue=True)
        )
        self.addParameter(
            QgsProcessingParameterBoolean("CLIP", tr("Découper le résultat sur la zone"), defaultValue=False)
        )
        common.advanced(self, QgsProcessingParameterString("GPKG_NAME", tr("Nom des fichiers"), optional=True))
        common.advanced(
            self,
            QgsProcessingParameterNumber(
                "BATCH_SIZE", tr("Tables par lot (0 = un seul job)"), defaultValue=0, minValue=0
            ),
        )
        self.addOutput(QgsProcessingOutputString("JOB_ID", tr("Identifiant du job")))

    def processAlgorithm(self, parameters, context, feedback):
        self._to_load = []
        client = common.client_for(feedback)
        request = common.build_request(self, parameters, context, feedback, client)
        folder = self.parameterAsString(parameters, "OUTPUT_FOLDER", context) or tempfile.gettempdir()
        add_to_project = self.parameterAsBool(parameters, "LOAD_RESULTS", context)
        clip = self.parameterAsBool(parameters, "CLIP", context)
        gpkg_name = self.parameterAsString(parameters, "GPKG_NAME", context).strip()
        size = self.parameterAsInt(parameters, "BATCH_SIZE", context)

        batches = [request.tables]
        if size and len(request.tables) > size:
            batches = split_evenly(request.tables, -(-len(request.tables) // size))

        jobs = []
        for number, tables in enumerate(batches, start=1):
            suffix = f" (lot {number}/{len(batches)})" if len(batches) > 1 else ""
            # un sous-dossier par lot : le serveur donne le même nom aux fichiers de chaque job
            dest = str(Path(folder) / f"lot{number}") if suffix else folder
            name = f"{gpkg_name}_lot{number}" if gpkg_name and suffix else gpkg_name
            body = request.body_for(tables)
            job = self._launch(client, request, body, suffix, number > 1, feedback)
            jobs.append(job.job_id)
            common.track(
                job,
                request,
                product_name=request.source_name + suffix,
                requested_tables=len(tables),
                output_dir=dest,
                gpkg_name=name,
                clip_to_extent=clip,
            )

            job = common.wait_for_job(client, job, feedback)
            if job is None:
                self._cancel(client, jobs[-1], feedback)
            common.check_success(client, job, feedback)
            result = common.retrieve(client, job.job_id, dest, len(tables), feedback)
            paths = result.paths
            if name:
                from gpf_extraction.gui.job_result_loader import apply_gpkg_name

                data = [p for p in paths if p.suffix.lower() != ".json"]
                paths = apply_gpkg_name(data, name, feedback.pushInfo)
            self._to_load.append(
                common.ToLoad(
                    paths=paths,
                    source_name=request.source_name,
                    add_to_project=add_to_project,
                    clip_wkt=request.extent_wkt if clip else "",
                )
            )

        return {"OUTPUT_FOLDER": str(Path(folder)), "JOB_ID": ";".join(jobs)}

    def _launch(self, client, request, body, suffix, retry_when_busy, feedback):
        job_name = f"{request.job_name}{suffix}" if request.job_name else ""
        retries = BUSY_RETRIES if retry_when_busy else 0
        while True:
            try:
                job = client.execute_named(request.process_id, body, job_name)
                break
            except (ApiRequestError, ConnectionError) as exc:
                if retries == 0 or getattr(exc, "status_code", None) != 429:
                    common.refused(body, exc, feedback)
                retries -= 1
                feedback.pushInfo(tr("Un job est encore en cours, nouvel essai dans 15 s."))
                if not common._pause(15, feedback):
                    common.fail(feedback, tr("Extraction annulée."))
        feedback.pushInfo(tr("Job lancé : {}").format(job.job_id))
        return job

    def _cancel(self, client, job_id, feedback) -> None:
        """L'utilisateur annule : le job lancé par ce traitement est supprimé du serveur."""
        try:
            client.delete_job(job_id)
            feedback.pushInfo(tr("Job annulé."))
            JobRegistry.remove_job(job_id)
            JobRegistry.ignore_job(job_id)
        except (ApiRequestError, ConnectionError) as exc:
            feedback.reportError(tr("Annulation du job impossible : {}").format(exc))
            feedback.reportError(
                tr("Le job {} continue sur le serveur : « Jobs en cours » permet de le suivre.").format(job_id)
            )
        common.fail(feedback, tr("Extraction annulée."))

    def postProcessAlgorithm(self, context, feedback):
        """Ajoute les fichiers téléchargés au projet : QGIS appelle cette étape dans le fil principal."""
        items, self._to_load = getattr(self, "_to_load", []), []
        common.load(items, context, feedback)
        return {}
