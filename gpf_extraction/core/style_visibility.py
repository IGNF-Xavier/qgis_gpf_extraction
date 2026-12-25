"""Après application d'un style du catalogue, garde tous les objets d'une couche à l'écran.

Constaté sur les styles BD TOPO : chaque règle est limitée à une plage
d'échelles, aucune ne prévoit les valeurs non listées (un objet sans règle
n'est pas dessiné), et des images référencées manquent dans le paquet.
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Optional

from qgis.core import (
    QgsFillSymbol,
    QgsLineSymbol,
    QgsMarkerSymbol,
    QgsRasterMarkerSymbolLayer,
    QgsRuleBasedRenderer,
    QgsSimpleMarkerSymbolLayer,
    QgsSingleSymbolRenderer,
    QgsSymbol,
    QgsSymbolLayer,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtGui import QColor


def ensure_all_features_visible(layer: QgsVectorLayer, sld_dir: Path) -> None:
    """Retouche le rendu issu d'un SLD pour qu'aucun objet ne reste invisible.

    :param layer: couche à laquelle le style vient d'être appliqué.
    :param sld_dir: dossier du fichier de style, où chercher les images citées.
    """
    layer.setScaleBasedVisibility(False)
    renderer = layer.renderer()
    if isinstance(renderer, QgsRuleBasedRenderer):
        root = renderer.rootRule()
        _open_scale_ranges(root.children())
        for rule in root.descendants():
            if rule.symbol() is not None:
                _repair_images(rule.symbol(), sld_dir)
        _fill_empty_rules(layer, root)
        _add_fallback_rule(layer, root)
    elif isinstance(renderer, QgsSingleSymbolRenderer):
        _repair_images(renderer.symbol(), sld_dir)
    layer.emitStyleChanged()
    layer.triggerRepaint()


def _open_scale_ranges(rules: list) -> None:
    """Étend aux échelles extrêmes les variantes les plus lointaine et la plus
    proche de chaque filtre. Les variantes intermédiaires ne changent pas, pour
    ne pas superposer deux symboles d'un même objet. (0 = sans limite.)"""
    groups: dict[str, list] = {}
    for rule in rules:
        groups.setdefault(rule.filterExpression(), []).append(rule)
    for group in groups.values():
        far_limits = [rule.minimumScale() for rule in group]
        farthest = 0 if 0 in far_limits else max(far_limits)
        nearest = min(rule.maximumScale() for rule in group)
        for rule in group:
            if rule.minimumScale() == farthest:
                rule.setMinimumScale(0)
            if rule.maximumScale() == nearest:
                rule.setMaximumScale(0)


def _fill_empty_rules(layer: QgsVectorLayer, root) -> None:
    """Donne un symbole aux règles qui n'en ont pas : QGIS 3.40.4 ne lit aucune image d'un style
    SLD et laisse la règle vide, donc les objets non dessinés."""
    def key(rule) -> tuple:  # les variantes d'échelle d'un même filtre sont distinctes
        return rule.filterExpression(), rule.minimumScale(), rule.maximumScale()

    rules = [rule for rule in root.descendants() if not rule.children()]
    drawn = {key(rule) for rule in rules if rule.symbol() is not None}
    for rule in rules:
        if rule.symbol() is None and key(rule) not in drawn:
            is_point = layer.geometryType() == QgsWkbTypes.GeometryType.PointGeometry
            rule.setSymbol(QgsMarkerSymbol([_dot()]) if is_point else _neutral_symbol(layer))
            drawn.add(key(rule))


def _dot() -> QgsSimpleMarkerSymbolLayer:
    """Point qui remplace une image absente ou illisible."""
    dot = QgsSimpleMarkerSymbolLayer()
    dot.setSize(2.4)
    dot.setColor(QColor(85, 85, 85))
    dot.setStrokeColor(QColor(255, 255, 255))
    return dot


def _add_fallback_rule(layer: QgsVectorLayer, root) -> None:
    rules = root.children()
    if not rules or any(rule.isElse() or not rule.filterExpression() for rule in rules):
        return
    label = QCoreApplication.translate("StyleVisibility", "Autres objets")
    root.appendChild(QgsRuleBasedRenderer.Rule(_neutral_symbol(layer), 0, 0, "", label, "", True))


def _neutral_symbol(layer: QgsVectorLayer) -> QgsSymbol:
    geometry = layer.geometryType()
    if geometry == QgsWkbTypes.GeometryType.PointGeometry:
        return QgsMarkerSymbol.createSimple(
            {"name": "circle", "size": "1.8", "color": "158,158,158", "outline_color": "77,77,77"}
        )
    if geometry == QgsWkbTypes.GeometryType.LineGeometry:
        return QgsLineSymbol.createSimple({"line_color": "127,127,127", "line_width": "0.3"})
    return QgsFillSymbol.createSimple(
        {"color": "190,190,190,110", "outline_color": "127,127,127", "outline_width": "0.2"}
    )


def _find_image(reference: str, sld_dir: Path) -> Optional[Path]:
    """Cherche une image citée par un style : au chemin indiqué, puis par son
    nom (sans tenir compte de la casse) à côté du style et dans `png/`."""
    if Path(reference).is_file():
        return Path(reference)
    name = Path(reference.replace("\\", "/")).name.lower()
    for folder in (sld_dir, sld_dir / "png"):
        if folder.is_dir():
            for candidate in folder.iterdir():
                if candidate.name.lower() == name and candidate.is_file():
                    return candidate
    return None


def _repair_images(symbol: QgsSymbol, sld_dir: Path) -> None:
    """Intègre au style les images trouvées (elles survivent ainsi au
    nettoyage du dossier temporaire) et remplace par un point les absentes."""
    for index in range(symbol.symbolLayerCount()):
        symbol_layer = symbol.symbolLayer(index)
        if symbol_layer.subSymbol() is not None:
            _repair_images(symbol_layer.subSymbol(), sld_dir)
        if symbol_layer.layerType() != "RasterMarker":
            continue
        # PyQGIS peut rendre un objet Python d'un autre type (adresse réutilisée) : type imposé.
        symbol_layer = sip.cast(sip.cast(symbol_layer, QgsSymbolLayer), QgsRasterMarkerSymbolLayer)
        reference = symbol_layer.path()
        if reference.startswith(("base64:", "http://", "https://")):
            continue
        image = _find_image(reference, sld_dir)
        if image is not None:
            symbol_layer.setPath("base64:" + base64.b64encode(image.read_bytes()).decode("ascii"))
        else:
            symbol.changeSymbolLayer(index, _dot())
