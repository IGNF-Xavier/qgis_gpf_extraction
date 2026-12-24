#! python3  # noqa: E265

"""Filtre attributaire simple d'une table : conditions « attribut, opérateur, valeur »
regroupables (ET / OU), traduites en clause SQL pour `relations.<table>.filters`.

Modèle : une liste d'éléments combinés selon `match` (« and » : toutes vraies, « or » : au moins une).
Un élément est une condition `{column, op, value}` ou un groupe `{match, items}` (même forme, imbriquable).

Même règle que `web/js/attribute-filter.js` (interface web) : les deux suites de tests
jouent les cas de `tests/fixtures/attribute_filter_cases.json`.

`filters` est une clause WHERE PostgreSQL libre côté service : les valeurs sont donc
toujours écrites comme des littéraux (apostrophes doublées), jamais recopiées telles quelles,
et les nombres sont vérifiés avant d'être écrits sans guillemets.
"""

from __future__ import annotations

import re
from typing import Iterable, Optional
from gpf_extraction.core.i18n import tr, tr_noop

#: Opérateurs proposés : identifiant -> libellé.
OPERATORS = {
    "eq": tr_noop("est égal à"),
    "ne": tr_noop("est différent de"),
    "lt": tr_noop("est inférieur à"),
    "le": tr_noop("est inférieur ou égal à"),
    "gt": tr_noop("est supérieur à"),
    "ge": tr_noop("est supérieur ou égal à"),
    "contains": tr_noop("contient"),
    "starts": tr_noop("commence par"),
    "in": tr_noop("fait partie de la liste"),
    "null": tr_noop("est vide"),
    "notnull": tr_noop("n'est pas vide"),
}

#: Opérateurs sans valeur à saisir.
NO_VALUE_OPERATORS = frozenset({"null", "notnull"})

_OPERATORS_BY_CATEGORY = {
    "number": ("eq", "ne", "lt", "le", "gt", "ge", "in", "null", "notnull"),
    "date": ("eq", "ne", "lt", "le", "gt", "ge", "null", "notnull"),
    "boolean": ("eq", "ne", "null", "notnull"),
    "text": ("eq", "ne", "contains", "starts", "in", "null", "notnull"),
}

_SQL_COMPARISON = {"eq": "=", "ne": "<>", "lt": "<", "le": "<=", "gt": ">", "ge": ">="}

_NUMBER_TYPES = re.compile(
    r"^(smallint|integer|int|int2|int4|int8|bigint|numeric|decimal|real|double precision|"
    r"float|float4|float8|smallserial|serial|bigserial|serial2|serial4|serial8)$"
)
_DATE_TYPES = re.compile(r"^(date|time|timestamp|timestamptz|timetz)( with(out)? time zone)?$")
_NUMBER_VALUE = re.compile(r"^-?\d+(\.\d+)?([eE][-+]?\d+)?$")
_SIMPLE_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")

_TRUE = {"true", "vrai", "oui", "1"}
_FALSE = {"false", "faux", "non", "0"}


def category(pg_type) -> str:
    """Catégorie d'un type PostgreSQL : `number`, `date`, `boolean`, `geometry` ou `text`."""
    base = re.sub(r"\s*\([^)]*\)", "", str(pg_type or "")).strip().lower()
    if base.startswith("geometry") or base.startswith("geography"):
        return "geometry"
    if base in ("boolean", "bool"):
        return "boolean"
    if _NUMBER_TYPES.match(base):
        return "number"
    if _DATE_TYPES.match(base):
        return "date"
    return "text"


def operators_for(pg_type) -> list:
    """Opérateurs utilisables pour ce type (vide pour une géométrie)."""
    return list(_OPERATORS_BY_CATEGORY.get(category(pg_type), ()))


def quote_identifier(name: str) -> str:
    """Nom de colonne tel quel s'il est simple, sinon entre guillemets doubles."""
    if _SIMPLE_IDENTIFIER.match(name):
        return name
    return '"' + name.replace('"', '""') + '"'


def _text_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _like_literal(value: str, prefix: str, suffix: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return _text_literal(prefix + escaped + suffix)


def _literal(value: str, cat: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError(tr("valeur manquante"))
    if cat == "number":
        normalized = value.replace(",", ".").replace(" ", "")
        if not _NUMBER_VALUE.match(normalized):
            raise ValueError(tr("« {} » n'est pas un nombre").format(value))
        return normalized
    if cat == "boolean":
        lowered = value.lower()
        if lowered in _TRUE:
            return "TRUE"
        if lowered in _FALSE:
            return "FALSE"
        raise ValueError(tr("« {} » n'est pas une valeur oui/non").format(value))
    return _text_literal(value)


def split_list(value: str) -> list:
    """Valeurs d'une liste : séparées par « ; » si la saisie en contient, sinon par « , »."""
    separator = ";" if ";" in value else ","
    return [part.strip() for part in value.split(separator) if part.strip()]


def build_condition(column: str, pg_type, operator: str, value: str = "") -> str:
    """Clause SQL d'une condition.

    :raises ValueError: opérateur inconnu ou incompatible avec le type, valeur manquante
        ou invalide (message en français, affichable tel quel).
    """
    cat = category(pg_type)
    if operator not in _OPERATORS_BY_CATEGORY.get(cat, ()):
        raise ValueError(
            tr("opérateur « {} » impossible pour cet attribut").format(tr(OPERATORS.get(operator, operator)))
        )
    col = quote_identifier(column)
    if operator == "null":
        return f"{col} IS NULL"
    if operator == "notnull":
        return f"{col} IS NOT NULL"
    value = (value or "").strip()
    if not value:
        raise ValueError(tr("valeur manquante"))
    if operator == "contains":
        return f"{col}::text ILIKE {_like_literal(value, '%', '%')}"
    if operator == "starts":
        return f"{col}::text ILIKE {_like_literal(value, '', '%')}"
    if operator == "in":
        items = split_list(value)
        if not items:
            raise ValueError(tr("liste vide"))
        return f"{col} IN ({', '.join(_literal(item, cat) for item in items)})"
    return f"{col} {_SQL_COMPARISON[operator]} {_literal(value, cat)}"


#: Combinaisons possibles d'une liste de conditions : identifiant -> libellé.
MATCHES = {"and": tr_noop("toutes les conditions (ET)"), "or": tr_noop("au moins une condition (OU)")}


def combine_conditions(clauses: Iterable[str], match: str = "and") -> Optional[str]:
    """Conditions combinées en ET (`and`) ou en OU (`or`), ou None s'il n'y en a aucune."""
    if match not in MATCHES:
        raise ValueError(tr("combinaison « {} » inconnue").format(match))
    clauses = [c for c in clauses if c]
    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    joiner = " OR " if match == "or" else " AND "
    return joiner.join(f"({c})" for c in clauses)


def is_group(item) -> bool:
    """Un élément de la liste est-il un groupe `{match, items}` (plutôt qu'une condition) ?"""
    return isinstance(item, dict) and "items" in item


def count_conditions(items: Iterable) -> int:
    """Nombre de conditions, groupes compris."""
    return sum(count_conditions(i.get("items") or []) if is_group(i) else 1 for i in items or [])


def merge_filters(spatial: Optional[str], attribute: Optional[str]) -> Optional[str]:
    """Filtre spatial et filtre attributaire combinés en ET (None si aucun des deux)."""
    if spatial and attribute:
        return f"({spatial}) AND ({attribute})"
    return spatial or attribute or None


def conditions_sql(conditions: Iterable, attribute_types: dict, match: str = "and") -> Optional[str]:
    """Clause d'une liste de conditions et de groupes (types : `{colonne: type_pg}`).

    Un groupe vide est ignoré ; un groupe d'une seule condition vaut cette condition.

    :raises ValueError: au premier problème, avec le nom de la colonne en tête du message.
    """
    clauses = []
    for item in conditions:
        if is_group(item):
            clauses.append(conditions_sql(item.get("items") or [], attribute_types, item.get("match", "and")))
            continue
        column = item.get("column", "")
        if column not in attribute_types:
            raise ValueError(tr("colonne « {} » inconnue").format(column))
        try:
            clauses.append(build_condition(column, attribute_types[column], item.get("op", ""), item.get("value", "")))
        except ValueError as exc:
            raise ValueError(f"{column} : {exc}") from exc
    return combine_conditions(clauses, match)
