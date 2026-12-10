#! python3  # noqa: E265

"""Construction de l'input `relations` (tables, colonnes, filtre spatial et attributaire),
sans interface : partagée par le sélecteur de tables du dialogue (`gui/wdg_relations_builder.py`)
et l'algorithme de traitement (`processing/alg_extract.py`).

Forme attendue par le service, par table :

    {"nom_table": {"attributes": ["col1", ...], "filters": "<clause WHERE PostGIS>"}}

Options d'une table (facultatives) : `{"attributes": [noms] | None, "conditions": [condition | groupe],
"match": "and" | "or", "expression": "<expression QGIS>"}` (voir `core/attribute_filter.py`).
`attributes` à None = toutes les colonnes ; la colonne géométrique est toujours gardée (le filtre
spatial et le chargement dans QGIS en ont besoin).
"""

from __future__ import annotations

from typing import Callable, Optional

from qgis.core import QgsGeometry, QgsRectangle

from gpf_extraction.core.attribute_filter import conditions_sql, merge_filters
from gpf_extraction.core.extent_fit import (
    DEFAULT_BUDGET_BYTES,
    MIN_FILTER_BYTES,
    TWKB_WRAPPER_BYTES,
    ExtentFit,
    fit_extent,
    to_polygons,
    twkb_precision,
)
from gpf_extraction.core.models import StoredDataTable
from gpf_extraction.core.predicates import DEFAULT_PREDICATES, effective_predicates
from gpf_extraction.core.twkb import to_hex

#: Correspondance prédicat (libellé UI) -> fonction PostGIS.
PREDICATE_SQL = {
    "Intersects": "ST_Intersects",
    "Contains": "ST_Contains",
    "Within": "ST_Within",
    "Disjoint": "ST_Disjoint",
    "Touches": "ST_Touches",
    "Crosses": "ST_Crosses",
    "Overlaps": "ST_Overlaps",
    "Equals": "ST_Equals",
}


def table_attributes(table: StoredDataTable, options: Optional[dict] = None) -> list:
    """Colonnes demandées pour la table, dans l'ordre de la table ; la géométrie toujours incluse."""
    chosen = (options or {}).get("attributes")
    if chosen is None:
        return list(table.attributes.keys())
    keep = set(chosen)
    geom = table.geometry_attribute
    return [name for name in table.attributes if name in keep or name == geom]


def table_attribute_filter(table: StoredDataTable, options: Optional[dict] = None) -> Optional[str]:
    """Clause du filtre attributaire de la table, ou None : expression QGIS traduite (`expression`) si
    elle est renseignée, sinon conditions et groupes combinés selon `match` (ET par défaut).

    :raises ValueError: condition incomplète ou invalide, expression non traduisible.
    """
    options = options or {}
    expression = (options.get("expression") or "").strip()
    if expression:
        from gpf_extraction.core.expression_sql import expression_to_sql

        return expression_to_sql(expression, table.attributes)
    conditions = options.get("conditions") or []
    return conditions_sql(conditions, table.attributes, options.get("match", "and")) if conditions else None


def other_bytes(tables: list, options_by_table: Optional[dict] = None, count: Optional[int] = None) -> int:
    """Poids de la requête hors filtres spatiaux : noms de tables, colonnes, filtres attributaires et
    entrées fixes. Pour un lot de `count` tables, le poids de toute la sélection est proraté."""
    options_by_table = options_by_table or {}
    total = 300
    for table in tables:
        options = options_by_table.get(table.name)
        total += len(table.name) + 40 + sum(len(a) + 4 for a in table_attributes(table, options))
        try:
            total += len(table_attribute_filter(table, options) or "")
        except ValueError:
            pass
    if count is not None and tables:
        return int(total * count / len(tables))
    return total


def filter_budget_bytes(n_tables: int, predicates: list, other: int) -> int:
    """Budget d'un filtre spatial (octets) : le reste du budget de la requête, réparti sur les copies du
    contour (tables × prédicats effectifs)."""
    copies = max(1, n_tables) * len(effective_predicates(predicates or DEFAULT_PREDICATES))
    return max(MIN_FILTER_BYTES, (DEFAULT_BUDGET_BYTES - other) // copies)


def compute_fit(
    geometry: QgsGeometry, srid: int, mode: str, max_bytes: int, cache: Optional[dict] = None
) -> ExtentFit:
    """Contour retenu pour ce budget, d'après la taille **encodée** (TWKB) du filtre."""
    return fit_extent(
        geometry,
        srid,
        mode,
        max_bytes=max_bytes,
        size_of=lambda geom, kind: len(to_hex(to_polygons(geom), twkb_precision(srid, kind))) + TWKB_WRAPPER_BYTES,
        cache=cache,
    )


def extent_sql_expression(fit: Optional[ExtentFit], rectangle: Optional[QgsRectangle], srid: int) -> Optional[str]:
    """Expression SQL de l'emprise : TWKB (`ST_GeomFromTWKB`) pour un contour, `ST_MakeEnvelope` pour un
    rectangle (BBox, ou contour remplacé par un rectangle unique)."""
    if fit is not None and fit.geometry is not None:
        twkb = to_hex(to_polygons(fit.geometry), twkb_precision(srid, fit.kind))
        return f"ST_SetSRID(ST_GeomFromTWKB(decode('{twkb}','hex')), {srid})"
    if rectangle is not None:
        return (
            f"ST_MakeEnvelope({rectangle.xMinimum()}, {rectangle.yMinimum()}, "
            f"{rectangle.xMaximum()}, {rectangle.yMaximum()}, {srid})"
        )
    return None


def spatial_filter(geometry_attribute: Optional[str], expression: Optional[str], predicates: list) -> Optional[str]:
    """Prédicats (réduits logiquement) combinés en OU, ou None sans géométrie ou sans emprise."""
    if not geometry_attribute or not expression:
        return None
    chosen = effective_predicates(predicates or DEFAULT_PREDICATES)
    clauses = [f"{PREDICATE_SQL[p]}({geometry_attribute}, {expression})" for p in chosen]
    return clauses[0] if len(clauses) == 1 else f"({' OR '.join(clauses)})"


def build_relations(
    tables: list,
    expression: Optional[str],
    predicates: list,
    options_by_table: Optional[dict] = None,
    on_error: Optional[Callable[[str, ValueError], None]] = None,
) -> dict:
    """Valeur de l'input `relations`.

    Une table dont le filtre attributaire est invalide part sans ce filtre si `on_error` est fourni
    (il est alors prévenu), sinon l'erreur remonte.
    """
    options_by_table = options_by_table or {}
    result: dict = {}
    for table in tables:
        options = options_by_table.get(table.name)
        entry: dict = {"attributes": table_attributes(table, options)}
        try:
            attribute = table_attribute_filter(table, options)
        except ValueError as exc:
            if on_error is None:
                raise ValueError(f"{table.name} — {exc}") from exc
            on_error(table.name, exc)
            attribute = None
        combined = merge_filters(spatial_filter(table.geometry_attribute, expression, predicates), attribute)
        if combined:
            entry["filters"] = combined
        result[table.name] = entry
    return result
