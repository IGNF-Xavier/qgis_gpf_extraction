#! python3  # noqa: E265

"""Traitement « Lancer une extraction » : crée le job et rend la main aussitôt.

La fenêtre du plugin passe par lui (avec la requête qu'elle a construite, paramètre `REQUEST`) ;
dans la Boîte à outils et les modèles, la requête se décrit par les autres paramètres.
"""

from __future__ import annotations

import json

from qgis.core import (
    QgsProcessingParameterBoolean,
    QgsProcessingParameterString,
    QgsProcessingOutputString,
)

from gpf_extraction.core.i18n import tr
from gpf_extraction.core.models import JobStatus
from gpf_extraction.processing import common


class SubmitAlgorithm(common.GpfAlgorithm):
    def name(self) -> str:
        return "submit"

    def displayName(self) -> str:
        return tr("Lancer une extraction")

    def shortHelpString(self) -> str:
        return tr(
            "Lance une extraction et rend la main sans attendre : « Récupérer le résultat d'un job » "
            "télécharge ensuite le résultat avec l'identifiant obtenu, et le job figure dans "
            "« Jobs en cours ».<br><br>"
            "Mêmes paramètres que « Extraire depuis la Géoplateforme ».<br>"
            "Un seul job à la fois par compte."
        )

    def initAlgorithm(self, config=None):
        common.add_request_parameters(self)
        common.advanced(
            self, QgsProcessingParameterBoolean("CLIP", tr("Découper le résultat sur la zone"), defaultValue=False)
        )
        common.advanced(
            self,
            QgsProcessingParameterString(
                "REQUEST", tr("Requête JSON complète (remplace les paramètres ci-dessus)"),
                multiLine=True, optional=True,
            ),
        )
        self.addOutput(QgsProcessingOutputString("JOB_ID", tr("Identifiant du job")))
        self.addOutput(QgsProcessingOutputString("STATUS", tr("Statut du job")))

    def checkParameterValues(self, parameters, context):
        if (parameters.get("REQUEST") or "").strip():
            return True, ""
        return super().checkParameterValues(parameters, context)

    def processAlgorithm(self, parameters, context, feedback):
        client = common.client_for(feedback)
        written = self.parameterAsString(parameters, "REQUEST", context).strip()
        if written:
            try:
                body = json.loads(written)
            except json.JSONDecodeError as exc:
                common.fail(feedback, tr("Le corps de requête JSON est invalide : {}").format(exc))
            process_id = self.parameterAsString(parameters, "PROCESS_ID", context).strip()
            name = self.parameterAsString(parameters, "JOB_NAME", context).strip()
            job = common.launch(client, process_id, body, name, feedback)
        else:
            request = common.build_request(self, parameters, context, feedback, client)
            body = request.body_for(request.tables)
            job = common.launch(client, request.process_id, body, request.job_name, feedback)
            common.track(
                job,
                request,
                product_name=request.source_name,
                requested_tables=len(request.tables),
                clip_to_extent=self.parameterAsBool(parameters, "CLIP", context),
                output_dir="",
                gpkg_name="",
            )
        self._keep(feedback, job)
        return {"JOB_ID": job.job_id, "STATUS": job.status}

    @staticmethod
    def _keep(feedback, job: JobStatus) -> None:
        """La fenêtre a besoin du job entier, pas seulement de son identifiant."""
        if isinstance(feedback, common.GuiFeedback):
            feedback.job = job


def submit_job(client, process_id: str, body: dict, job_name: str = "") -> JobStatus:
    """Lancement depuis la fenêtre. Lève `ApiRequestError` ou `ConnectionError` comme le client."""
    feedback = common.GuiFeedback(client=client)
    common.run_algorithm(
        SubmitAlgorithm(),
        {"PROCESS_ID": process_id, "REQUEST": json.dumps(body), "JOB_NAME": job_name},
        feedback,
    )
    return feedback.job
