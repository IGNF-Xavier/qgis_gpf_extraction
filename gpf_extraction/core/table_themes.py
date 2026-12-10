#! python3  # noqa: E265

"""Classement des tables d'un produit par thème (BD TOPO® : Administratif, Bâti, Transport...).

Le service d'extraction ne donne pas de thème pour une table (seulement son nom, son type, sa clé et
ses colonnes) : le classement vient de `resources/table_themes.json`, partagé avec l'interface web
(`web/js/table-themes.js`, mêmes cas de test). Une table que ce fichier ne connaît pas (nouvelle table
du produit) va dans le groupe « Autres » : elle reste proposée.

Pas de dépendance à QGIS : testable en Python seul.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Optional

THEMES_FILE = Path(__file__).resolve().parent.parent / "resources" / "table_themes.json"


@lru_cache(maxsize=1)
def load_catalog(path: Optional[str] = None) -> dict:
    """Contenu du fichier de classement (mis en cache)."""
    with open(path or THEMES_FILE, encoding="utf-8") as handle:
        return json.load(handle)


def _normalize(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def product_entry(product: str, catalog: Optional[dict] = None) -> Optional[dict]:
    """Entrée du classement qui s'applique à ce produit (nom ou titre), ou None."""
    name = _normalize(product)
    if not name:
        return None
    for entry in (catalog or load_catalog()).get("products", []):
        if any(_normalize(token) in name for token in entry.get("match", [])):
            return entry
    return None


def group_tables(table_names: Iterable[str], product: str, catalog: Optional[dict] = None) -> Optional[list]:
    """Tables regroupées par thème : `[(thème, [tables])]` dans l'ordre des thèmes du fichier, tables
    dans l'ordre reçu, thèmes vides omis, tables inconnues dans le groupe « Autres » (en dernier).

    :return: None si aucun classement ne s'applique à ce produit (liste à plat).
    """
    entry = product_entry(product, catalog)
    if entry is None:
        return None
    names = list(table_names)
    theme_of = {}
    for theme in entry.get("themes", []):
        for table in theme.get("tables", []):
            theme_of.setdefault(table, theme["name"])
    groups = []
    for theme in entry.get("themes", []):
        members = [n for n in names if theme_of.get(n) == theme["name"]]
        if members:
            groups.append((theme["name"], members))
    others = [n for n in names if n not in theme_of]
    if others:
        groups.append((entry.get("other") or "Autres", others))
    return groups
