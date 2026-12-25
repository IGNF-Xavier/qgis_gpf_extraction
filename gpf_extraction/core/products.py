#! python3  # noqa: E265

"""Retrouve un produit à partir d'un nom saisi à la main.

L'identifiant d'un processus est long, n'apparaît pas à l'écran et change à chaque millésime : un
modèle ou un script désigne donc plutôt le produit par une partie de son nom (ex. `BDTOPO_FRA`).
"""

from __future__ import annotations

import re

_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})|(\d{2})-(\d{2})-(\d{4})")


def _normalize(text: str) -> str:
    return text.replace("®", "").casefold().strip()


def _edition(title: str) -> str:
    """Millésime porté par le titre, sous la forme AAAA-MM-JJ ("" s'il n'y en a pas)."""
    match = _DATE.search(title)
    if not match:
        return ""
    if match.group(1):
        return "-".join(match.group(1, 2, 3))
    return "-".join(match.group(6, 5, 4))


def resolve_product(processes: list, query: str) -> tuple:
    """Cherche `query` parmi les produits (objets avec `id` et `title`).

    Accepte un identifiant exact, un titre exact ou une partie de titre. Quand plusieurs titres ne
    diffèrent que par leur millésime, le plus récent est retenu.

    :return: (produit, []) ou (None, produits à proposer)
    """
    wanted = _normalize(query)
    if not wanted:
        return None, list(processes)
    for process in processes:
        if process.id == query.strip():
            return process, []
    found = [p for p in processes if _normalize(p.title) == wanted]
    found = found or [p for p in processes if wanted in _normalize(p.title)]
    if len(found) == 1:
        return found[0], []
    same_product = len({_DATE.sub("", _normalize(p.title)) for p in found}) == 1
    if same_product and all(_edition(p.title) for p in found):
        return max(found, key=lambda p: _edition(p.title)), []
    return None, found or list(processes)
