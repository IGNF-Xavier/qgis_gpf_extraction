#! python3  # noqa: E265

"""Suivi d'un job d'extraction (polling asynchrone + téléchargement du résultat).

Ce dialogue n'est **pas modal** : il ne bloque pas l'utilisation du reste
de QGIS pendant qu'un job tourne côté serveur (potentiellement plusieurs
minutes). Le job est par ailleurs mémorisé dans `core/job_registry.py`, ce
qui permet de le retrouver plus tard (statut, téléchargement) via
`gui/dlg_jobs.py`, y compris après fermeture et réouverture de QGIS.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Optional

from qgis.core import Qgis, QgsProject
from qgis.PyQt.QtCore import QCoreApplication, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QVBoxLayout,
)

from gpf_extraction.core.exceptions import ApiRequestError, JobFailedError
from gpf_extraction.core.extraction_api_client import ExtractionApiClient
from gpf_extraction.core.gpkg_merge import build_generation_report, count_layers, remove_empty_layers
from gpf_extraction.core.job_batch import BatchQueue
from gpf_extraction.core.job_registry import JobRegistry
from gpf_extraction.core.models import JobStatus
from gpf_extraction.gui.job_result_loader import load_results
from gpf_extraction.toolbelt import PlgLogger

#: Garde une référence Python vivante sur chaque dialogue non-modal affiché,
#: pour ne pas dépendre de l'appelant (celui qui a créé le dialogue peut se
#: fermer avant que le suivi ne se termine). Nettoyé au fur et à mesure via
#: le signal `finished`.
_ACTIVE_MONITORS: list["JobMonitorDialog"] = []


class JobMonitorDialog(QDialog):
    finished_ok = pyqtSignal(str)  # émis avec le chemin du fichier téléchargé

    def __init__(
        self,
        client: ExtractionApiClient,
        job: JobStatus,
        output_dir: Optional[str],
        add_to_project: bool,
        project: QgsProject,
        poll_interval_seconds: int = 15,
        product_name: str = "",
        requested_tables: int = 0,
        gpkg_name: str = "",
        clip_to_extent: bool = False,
        extent_wkt: str = "",
        extent_crs: str = "",
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Extraction en cours"))
        self.setMinimumWidth(420)
        # Non-modal : ne bloque pas le reste de QGIS pendant le suivi.
        self.setModal(False)

        self.log = PlgLogger().log
        self._client = client
        self._job = job
        self._output_dir = output_dir
        self._add_to_project = add_to_project
        self._project = project
        self._product_name = product_name
        self._requested_tables = requested_tables
        self._gpkg_name = gpkg_name
        self._clip_to_extent = clip_to_extent
        self._extent_wkt = extent_wkt
        self._extent_crs = extent_crs
        self._downloaded_path: Optional[str] = None
        self._batch_continued = False
        self._last_poll_message = ""

        layout = QVBoxLayout(self)

        self.lbl_status = QLabel(self.tr("Job {} : {}").format(job.job_id, job.status))
        self.lbl_status.setWordWrap(True)
        layout.addWidget(self.lbl_status)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 0)  # indéterminé : l'API ne fournit pas de %
        layout.addWidget(self.progress_bar)

        self.txt_logs = QPlainTextEdit(self)
        self.txt_logs.setReadOnly(True)
        self.txt_logs.setMinimumHeight(120)
        layout.addWidget(self.txt_logs)

        hint = QLabel(
            self.tr(
                "Cette fenêtre peut être fermée sans interrompre l'extraction : "
                "retrouvez-la plus tard via le menu « Jobs en cours »."
            )
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #666;")
        layout.addWidget(hint)

        self.button_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.button_box.rejected.connect(self._cancel_or_close)
        layout.addWidget(self.button_box)

        _ACTIVE_MONITORS.append(self)
        self.finished.connect(self._on_dialog_finished)

        self._timer = QTimer(self)
        self._timer.setInterval(max(1, poll_interval_seconds) * 1000)
        self._timer.timeout.connect(self._poll)
        self._timer.start()
        self._poll()

    def tr(self, message: str) -> str:
        return QCoreApplication.translate(self.__class__.__name__, message)

    def _on_dialog_finished(self, _result: int) -> None:
        if self in _ACTIVE_MONITORS:
            _ACTIVE_MONITORS.remove(self)

    # ------------------------------------------------------------------
    # Polling
    # ------------------------------------------------------------------
    def _poll(self) -> None:
        try:
            self._job = self._client.get_job(self._job.job_id)
        except (ApiRequestError, ConnectionError) as exc:
            self._append_poll_message(self.tr("Erreur lors de la vérification du statut : {}").format(exc))
            return

        self.lbl_status.setText(
            self.tr("Job {} : {}").format(self._job.job_id, self._job.status)
        )
        JobRegistry.update_job(self._job.job_id, last_known_status=self._job.status)
        if self._job.message:
            self._append_poll_message(self._job.message)

        if self._job.is_successful:
            self._timer.stop()
            self._on_success()
        elif self._job.is_failed:
            self._timer.stop()
            self._on_failure()

    def _append_log(self, message: str) -> None:
        self.txt_logs.appendPlainText(message)

    def _append_poll_message(self, message: str) -> None:
        """Le même message revient à chaque interrogation : il n'est écrit que lorsqu'il change."""
        if message != self._last_poll_message:
            self._last_poll_message = message
            self._append_log(message)

    # ------------------------------------------------------------------
    # Fin de job
    # ------------------------------------------------------------------
    def _on_success(self) -> None:
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(1)
        self._append_log(self.tr("Extraction terminée, récupération du résultat..."))

        try:
            result = self._client.get_job_results(self._job.job_id)
        except (ApiRequestError, JobFailedError) as exc:
            self._append_log(self.tr("Impossible de récupérer le résultat : {}").format(exc))
            if getattr(exc, "log", ""):
                self._append_log(exc.log)
            self._notify(False, self.tr("terminée, mais le résultat n'a pas pu être récupéré"))
            self._finish_as_closable()
            return

        if result.logs:
            self._append_log(result.logs)

        if not result.extract_data_href:
            self._append_log(
                self.tr(
                    "Aucun fichier de résultat renvoyé par l'API (voir le résumé : {})"
                ).format(result.summary_href or "-")
            )
            self._notify(False, self.tr("terminée, mais sans fichier de résultat"))
            self._finish_as_closable()
            return

        dest_dir = Path(self._output_dir) if self._output_dir else Path(tempfile.gettempdir())
        dest_dir.mkdir(parents=True, exist_ok=True)

        self._append_log(self.tr("Téléchargement vers {}...").format(dest_dir))
        try:
            downloaded_paths = self._client.download_all_results(
                result.extract_data_href, dest_dir
            )
        except (ApiRequestError, ConnectionError) as exc:
            self._append_log(self.tr("Échec du téléchargement : {}").format(exc))
            self._notify(False, self.tr("terminée, mais le téléchargement a échoué"))
            self._finish_as_closable()
            return

        self._downloaded_path = str(dest_dir)
        JobRegistry.update_job(self._job.job_id, downloaded_path=self._downloaded_path)
        for downloaded_path in downloaded_paths:
            self._append_log(self.tr("Téléchargé : {}").format(downloaded_path))

        # Compté avant le nettoyage des couches vides : ce nombre reflète ce
        # que le serveur a réellement livré, à comparer au nombre de tables
        # demandées. Le nettoyage qui suit retire volontairement des
        # couches (celles sans aucune entité) ; ce n'est pas un écart à
        # signaler comme une anomalie.
        data_paths = [p for p in downloaded_paths if p.suffix.lower() != ".json"]
        delivered = count_layers(data_paths)

        removed_layers = remove_empty_layers(downloaded_paths)

        all_empty = self._append_generation_report(delivered, removed_layers)
        if all_empty:
            self._warn_all_empty()

        if self._add_to_project:
            load_results(
                downloaded_paths,
                self._project,
                self._product_name,
                log=self._append_log,
                parent=self,
                gpkg_name=self._gpkg_name,
                clip_wkt=self._extent_wkt if self._clip_to_extent else "",
                clip_crs=self._extent_crs,
            )

        self._notify(
            not all_empty,
            self.tr("terminée, résultat vide (voir le rapport)")
            if all_empty
            else self.tr("terminée{} : {}").format(
                self.tr(", couches ajoutées au projet") if self._add_to_project else "", self._downloaded_path
            ),
        )
        self.finished_ok.emit(self._downloaded_path)
        self._finish_as_closable()

    def _notify(self, ok: bool, detail: str) -> None:
        """Signale la fin du job même si l'utilisateur travaille ailleurs : barre de messages de QGIS
        (avec un bouton pour rouvrir ce suivi) et clignotement de QGIS dans la barre des tâches."""
        tracked = JobRegistry.get_job(self._job.job_id)
        name = (tracked.comment if tracked else "") or self._product_name or self._job.job_id
        try:
            from qgis.utils import iface
        except ImportError:
            iface = None
        has_gui = iface is not None and iface.mainWindow() is not None
        self.log(
            message=self.tr("Extraction « {} » {}.").format(name, detail),
            log_level=Qgis.MessageLevel.Success if ok else Qgis.MessageLevel.Warning,
            push=has_gui,  # pas de barre de messages sans interface (tests, exécution sans fenêtre)
            duration=15 if ok else 0,
            button=has_gui,
            button_text=self.tr("Voir le suivi"),
            button_connect=self._bring_to_front,
        )
        if has_gui:
            QApplication.alert(iface.mainWindow())

    def _bring_to_front(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _append_generation_report(self, delivered: int, removed_layers: list[str]) -> bool:
        """Construit un petit rapport de génération (nombre de tables
        demandées comparé au nombre de couches réellement livrées par le
        serveur, couches vides retirées, échecs de téléchargement
        éventuels) et le journalise à la fois dans cette fenêtre et dans le
        panneau de messages QGIS.

        Cette double journalisation est volontaire : cette fenêtre de
        suivi n'est pas persistante (fermée, ou perdue en cas de plantage
        de QGIS, l'utilisateur n'a alors plus accès au rapport), alors que
        le panneau de messages QGIS reste consultable après coup.

        :param delivered: nombre de couches livrées par le serveur, compté
            *avant* le retrait des couches vides (sans quoi la comparaison
            au nombre de tables demandées signalerait à tort un écart à
            chaque table sans entité dans l'emprise — un cas normal, pas
            une anomalie).
        :type delivered: int

        :return: True si le résultat est entièrement vide (voir
            `build_generation_report`) — un cas qui mérite, en plus, un
            avertissement qu'on ne peut pas manquer (cf. `_warn_all_empty`).
        :rtype: bool
        """
        failures = getattr(self._client, "last_download_failures", None) or []
        report_lines, all_empty = build_generation_report(
            self._requested_tables, delivered, removed_layers, failures
        )

        if report_lines:
            self._append_log(self.tr("Rapport :"))
            for line in report_lines:
                self._append_log(f"  {line}")

            self.log(
                message="Rapport de génération ({}) :\n{}".format(
                    self._job.job_id, "\n".join(report_lines)
                ),
                log_level=Qgis.MessageLevel.Warning if all_empty else Qgis.MessageLevel.Info,
            )

        return all_empty

    def _warn_all_empty(self) -> None:
        """Avertissement bloquant pour le cas où toutes les couches livrées
        sont revenues vides malgré un job signalé réussi par le serveur —
        voir `build_generation_report` pour le détail de ce constat."""
        QMessageBox.warning(
            self,
            self.tr("Résultat vide"),
            self.tr(
                "Le serveur a signalé ce job comme réussi, mais aucune des {} table(s) "
                "demandée(s) ne contient de donnée : le GeoPackage téléchargé n'a plus "
                "aucune couche après le retrait des couches vides.\n\n"
                "Ce cas a été observé en conditions réelles sur une extraction "
                "multi-tables avec fusion (« Fusionner toutes les tables en un seul "
                "fichier ») sur une emprise à l'échelle de la France entière : le "
                "serveur répond en quelques secondes à peine pour chaque table (bien "
                "trop rapide pour un vrai traitement à cette échelle), signe que "
                "quelque chose s'est mal passé côté service plutôt qu'une absence "
                "réelle de données. Essayez de décocher la fusion, de réduire le "
                "nombre de tables ou l'emprise, ou de relancer plus tard."
            ).format(self._requested_tables),
        )

    def _on_failure(self) -> None:
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        cancelled = self._job.status.upper() == "DISMISSED"
        self._append_log(
            self.tr("L'extraction a été annulée.")
            if cancelled
            else self.tr("L'extraction a échoué (statut : {}).").format(self._job.status)
        )
        log_text = self._append_failure_log()
        self._notify(False, self.tr("annulée") if cancelled else self.tr("en échec"))
        self._finish_as_closable()
        if log_text:
            # Ajouté après `_finish_as_closable`, qui vide la barre de boutons.
            self.btn_copy_log = self.button_box.addButton(
                self.tr("Copier le journal"), QDialogButtonBox.ButtonRole.ActionRole
            )
            self.btn_copy_log.clicked.connect(lambda: QApplication.clipboard().setText(log_text))

    def _append_failure_log(self) -> str:
        """Affiche le journal du traitement d'un job en échec et le renvoie ("" s'il n'y en a pas).
        Un job annulé (DISMISSED) n'en a pas."""
        if self._job.status.upper() != "FAILED":
            return ""
        try:
            log_text = self._client.get_job_failure_log(self._job.job_id)
        except (ApiRequestError, ConnectionError) as exc:
            self._append_log(self.tr("Journal du traitement indisponible : {}").format(exc))
            return ""
        if not log_text:
            self._append_log(self.tr("Le service n'a fourni aucun journal pour ce job."))
            return ""
        self.resize(max(self.width(), 640), max(self.height(), 420))
        self._append_log(self.tr("Journal du traitement :"))
        self._append_log(log_text)
        return log_text

    def _continue_batches(self) -> None:
        """Extraction découpée en lots : le job est terminé (ou en échec), le suivant peut partir —
        le service n'en accepte qu'un à la fois. Une seule fois par suivi."""
        if self._batch_continued:
            return
        self._batch_continued = True
        from gpf_extraction.gui.batch_runner import launch_next_batch

        if launch_next_batch(self._client, self._project, parent=self.parent()):
            self._append_log(self.tr("Lot suivant de l'extraction découpée lancé (ou en attente de son tour)."))

    def _finish_as_closable(self) -> None:
        self._continue_batches()
        # Le bouton "Close" a le rôle RejectRole : il déclenche donc le
        # signal `rejected`, déjà branché sur `_cancel_or_close`, qui
        # accepte la boîte de dialogue puisque le timer est alors arrêté.
        self.button_box.clear()
        self.button_box.addButton(QDialogButtonBox.StandardButton.Close)

    # ------------------------------------------------------------------
    # Annulation
    # ------------------------------------------------------------------
    def _cancel_or_close(self) -> None:
        if not self._timer.isActive():
            self.accept()
            return
        self._timer.stop()
        try:
            self._client.delete_job(self._job.job_id)
        except (ApiRequestError, ConnectionError) as exc:
            # 404 ou 410 : le job n'existe plus côté serveur, il n'y a plus rien à suivre.
            if getattr(exc, "status_code", None) not in (404, 410):
                self._keep_following(exc)
                return
        JobRegistry.remove_job(self._job.job_id)
        JobRegistry.ignore_job(self._job.job_id)
        # Annuler un lot abandonne aussi les suivants : c'est l'utilisateur qui arrête l'extraction.
        BatchQueue.clear()
        self.reject()

    def _keep_following(self, error: Exception) -> None:
        """L'annulation a échoué : le job tourne toujours, il reste dans la liste et son suivi continue.
        Les lots suivants d'une extraction découpée sont abandonnés, comme demandé."""
        self.log(
            message=f"Erreur lors de l'annulation du job {self._job.job_id} : {error}",
            log_level=Qgis.MessageLevel.Warning,
        )
        self._append_log(self.tr("L'annulation a échoué : le job continue sur le serveur, son suivi aussi."))
        self._append_log(str(error))
        if BatchQueue.pending_count():
            BatchQueue.clear()
            self._append_log(self.tr("Les lots suivants sont abandonnés."))
        self._timer.start()
