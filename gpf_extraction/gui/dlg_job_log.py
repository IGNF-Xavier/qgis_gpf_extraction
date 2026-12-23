#! python3  # noqa: E265

"""Journal du traitement d'un job en échec, à lire et à copier (ex. dans un signalement)."""

from __future__ import annotations

from qgis.PyQt.QtCore import QCoreApplication, Qt
from qgis.PyQt.QtGui import QFontDatabase
from qgis.PyQt.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class JobLogDialog(QDialog):
    def __init__(self, job_id: str, log_text: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Journal du job en échec"))
        self.setMinimumSize(640, 420)

        layout = QVBoxLayout(self)

        label = QLabel(self.tr("Journal du traitement du job {} :").format(job_id))
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(label)

        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.txt_log.setPlainText(log_text)
        layout.addWidget(self.txt_log, stretch=1)

        self.btn_copy = QPushButton(self.tr("Copier le journal"))
        self.btn_copy.clicked.connect(self._copy)
        layout.addWidget(self.btn_copy)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def tr(self, message: str) -> str:
        return QCoreApplication.translate(self.__class__.__name__, message)

    def _copy(self) -> None:
        QApplication.clipboard().setText(self.txt_log.toPlainText())
