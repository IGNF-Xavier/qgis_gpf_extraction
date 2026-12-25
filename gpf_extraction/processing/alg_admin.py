#! python3  # noqa: E265

"""Traitement « Emprise d'une commune, d'un département ou d'une région » : la même recherche que la
fenêtre, sous forme de couche de polygones à brancher sur le paramètre « Zone » d'une extraction.
"""

from __future__ import annotations

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsFeatureSink,
    QgsField,
    QgsFields,
    QgsProcessingException,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterString,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import QMetaType, QVariant

from gpf_extraction.core.admin_boundary import AdminBoundaryClient
from gpf_extraction.core.exceptions import AdminBoundaryNotFoundError
from gpf_extraction.core.i18n import tr
from gpf_extraction.processing import common

_KINDS = ("", "Commune", "Département", "Région")

try:  # QGIS ≥ 3.38
    _STRING = QMetaType.Type.QString
    QgsField("essai", _STRING)
except (AttributeError, TypeError):
    _STRING = QVariant.String
try:
    _MULTIPOLYGON = Qgis.WkbType.MultiPolygon
except AttributeError:
    _MULTIPOLYGON = QgsWkbTypes.MultiPolygon


def _toponym(label: str) -> str:
    return label.rsplit(" (", 1)[0]


class AdminBoundaryAlgorithm(common.GpfAlgorithm):
    def name(self) -> str:
        return "adminboundary"

    def displayName(self) -> str:
        return tr("Emprise d'une commune, d'un département ou d'une région")

    def shortHelpString(self) -> str:
        return tr(
            "Cherche une entité administrative par son nom et en fait une couche de polygones, à "
            "brancher sur le paramètre « Zone » d'une extraction.<br><br>"
            "Si plusieurs entités correspondent, le journal les liste : précisez le type ou le code "
            "INSEE. Aucun compte n'est nécessaire."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterString("NAME", tr("Nom")))
        self.addParameter(
            QgsProcessingParameterEnum(
                "KIND", tr("Type"), options=[tr("Tous"), tr("Commune"), tr("Département"), tr("Région")], defaultValue=0
            )
        )
        self.addParameter(QgsProcessingParameterString("CODE", tr("Code INSEE (facultatif)"), optional=True))
        self.addParameter(QgsProcessingParameterFeatureSink("OUTPUT", tr("Emprise"), common._POLYGONS))

    def processAlgorithm(self, parameters, context, feedback):
        name = self.parameterAsString(parameters, "NAME", context).strip()
        kind = _KINDS[self.parameterAsEnum(parameters, "KIND", context)]
        code = self.parameterAsString(parameters, "CODE", context).strip()
        try:
            found = AdminBoundaryClient().search(name)
        except (AdminBoundaryNotFoundError, ConnectionError) as exc:
            raise QgsProcessingException(str(exc)) from exc
        if kind:
            found = [r for r in found if r.kind == tr(kind)]
        if code:
            found = [r for r in found if r.code == code]
        exact = [r for r in found if _toponym(r.label).casefold() == name.casefold()]
        found = exact or found
        if not found:
            raise QgsProcessingException(tr("Aucune entité administrative ne correspond à « {} ».").format(name))
        if len(found) > 1:
            listed = "\n".join(f"- {r.label} {r.code}".rstrip() for r in found)
            raise QgsProcessingException(
                tr("Plusieurs entités correspondent, précisez le type ou le code INSEE :\n{}").format(listed)
            )
        result = found[0]

        fields = QgsFields()
        for field_name in ("nom", "type", "code"):
            fields.append(QgsField(field_name, _STRING))
        sink, destination = self.parameterAsSink(
            parameters, "OUTPUT", context, fields, _MULTIPOLYGON, QgsCoordinateReferenceSystem("EPSG:4326")
        )
        feature = QgsFeature(fields)
        geometry = result.geometry
        geometry.convertToMultiType()
        feature.setGeometry(geometry)
        feature.setAttributes([_toponym(result.label), result.kind, result.code])
        sink.addFeature(feature, QgsFeatureSink.Flag.FastInsert)
        feedback.pushInfo(tr("Emprise retenue : {}").format(result.label))
        return {"OUTPUT": destination}
