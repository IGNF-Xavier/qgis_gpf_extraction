#! python3  # noqa: E265

"""
    Processing provider module.
"""

# PyQGIS
from qgis.core import QgsProcessingProvider
from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtGui import QIcon

# project
from gpf_extraction.__about__ import DIR_PLUGIN_ROOT, __version__

# ############################################################################
# ########## Classes ###############
# ##################################


class GpfExtractionProvider(QgsProcessingProvider):
    """
    Processing provider class.
    """

    def loadAlgorithms(self):
        """Loads all algorithms belonging to this provider."""
        from gpf_extraction.processing.alg_admin import AdminBoundaryAlgorithm
        from gpf_extraction.processing.alg_extract import ExtractAlgorithm
        from gpf_extraction.processing.alg_retrieve import RetrieveAlgorithm
        from gpf_extraction.processing.alg_submit import SubmitAlgorithm

        for algorithm in (ExtractAlgorithm, SubmitAlgorithm, RetrieveAlgorithm, AdminBoundaryAlgorithm):
            self.addAlgorithm(algorithm())

    def id(self) -> str:
        """Unique provider id, used for identifying it. \
        This string should be unique, \
        short, character only string, eg "qgis" or "gdal". \
        This string should not be localised.

        :return: provider ID
        :rtype: str
        """
        return "gpf_extraction"

    def name(self) -> str:
        """Returns the provider name, which is used to describe the provider
        within the GUI. This string should be short
        (e.g. "Lastools") and localised.

        :return: provider name
        :rtype: str
        """
        return self.tr("GPF Extraction")

    def longName(self) -> str:
        """Longer version of the provider name, which can include
        extra details such as version numbers. E.g. "Lastools LIDAR tools".
        This string should be localised. The default
        implementation returns the same string as name().

        :return: provider long name
        :rtype: str
        """
        return self.tr("Extraction Géoplateforme")

    def icon(self) -> QIcon:
        """QIcon used for your provider inside the Processing toolbox menu.

        :return: provider icon
        :rtype: QIcon
        """
        return QIcon(
            str(DIR_PLUGIN_ROOT / "resources/images/default_icon.png")
        )  # noqa: E501

    def tr(self, message: str) -> str:
        """Get the translation for a string using Qt translation API.

        :param message: String for translation.
        :type message: str, QString

        :returns: Translated version of message.
        :rtype: str
        """
        # noinspection PyTypeChecker,PyArgumentList,PyCallByClass
        return QCoreApplication.translate(self.__class__.__name__, message)

    def versionInfo(self) -> str:
        """Version information for the provider, \
        or an empty string if this is not \
        applicable (e.g. for inbuilt Processing providers). \
        For plugin based providers, \
        this should return the plugin’s version identifier.

        :return: version
        :rtype: str
        """
        return __version__
