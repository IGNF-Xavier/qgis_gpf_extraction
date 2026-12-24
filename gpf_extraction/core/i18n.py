"""Traduction des textes écrits hors des classes de l'interface (contexte « GpfExtraction »).

Les textes du code sont en français ; `resources/i18n/gpf_extraction_en.ts` en donne l'anglais
(mis à jour par `tools/update_translations.py`).
"""

from __future__ import annotations

try:
    from qgis.PyQt.QtCore import QCoreApplication
except ImportError:  # modules de calcul utilisables sans QGIS (tests unitaires)
    QCoreApplication = None

CONTEXT = "GpfExtraction"


def tr(message: str) -> str:
    """Le texte dans la langue chargée (inchangé sans traducteur)."""
    if QCoreApplication is None:
        return message
    return QCoreApplication.translate(CONTEXT, message)


def tr_noop(message: str) -> str:
    """Marque le texte d'une constante, traduit par `tr` au moment de l'affichage."""
    return message
