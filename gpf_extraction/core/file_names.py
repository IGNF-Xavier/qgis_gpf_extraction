"""Noms de fichiers de résultat : un fichier déjà présent n'est jamais écrasé."""

from __future__ import annotations

from pathlib import Path
from typing import Optional


def free_path(path: Path, keep_table: bool = False, own: Optional[Path] = None) -> Path:
    """`path`, ou le premier `nom_2`, `nom_3`... inutilisé.

    :param keep_table: les fichiers du service s'appellent `schéma.table.gpkg` : le numéro
        est alors placé avant `.table`, pour que le nom de la table reste lisible.
    :param own: fichier en cours de renommage, dont le nom ne compte pas comme pris.
    """
    head, dot, table = path.stem.rpartition(".") if keep_table else ("", "", "")
    candidate, number = path, 1
    while candidate.exists() and candidate != own:
        number += 1
        stem = f"{head}_{number}{dot}{table}" if dot else f"{path.stem}_{number}"
        candidate = path.with_name(f"{stem}{path.suffix}")
    return candidate
