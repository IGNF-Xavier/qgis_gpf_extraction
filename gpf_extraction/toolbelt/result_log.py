from qgis.PyQt.QtWidgets import QDialog, QVBoxLayout

# project
from gpf_extraction.core.i18n import tr
from gpf_extraction.__about__ import __title__


class ResultLogger(QDialog):
    def __init__(self, parent=None, good_result=None, bad_result=None, no_result=None):
        """Constructor."""
        super().__init__(parent)
        self.setObjectName(f"{__title__}")

        self.setWindowTitle(tr("Log des résultats"))

        self.layout = QVBoxLayout()
