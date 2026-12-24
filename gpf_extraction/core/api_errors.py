#! python3  # noqa: E265

"""Conseil à afficher pour une erreur du service, selon le code HTTP.

Même règle que `describeApiError` dans `web/js/api.js` : seule la manière de se reconnecter
diffère (configuration d'authentification QGIS ici, jeton collé côté web).
"""

from __future__ import annotations

from typing import Optional
from gpf_extraction.core.i18n import tr, tr_noop

MERGE_HINT = tr_noop(
    "Piste : {tables} tables sont demandées avec « Fusionner toutes les tables en un seul fichier ». "
    "Un refus (HTTP 500) avait été constaté le 2026-09-01 avec cette option à 59 tables (non reproduit "
    "depuis). Essayez sans fusion ou avec moins de tables."
)


def error_hint(status_code: Optional[int], merge: bool = False, tables: int = 0) -> str:
    """Explication et piste d'action pour un code HTTP (chaîne vide si aucune à proposer)."""
    if not status_code:
        return tr("Le service n'a pas pu être joint : vérifiez la connexion réseau (proxy, pare-feu).")
    if status_code == 400:
        return tr("Le service a jugé la requête invalide : le détail est dans la réponse ci-dessous.")
    if status_code == 401:
        return tr("Authentification refusée ou expirée : reconnectez-vous (« Changer de compte... »).")
    if status_code == 403:
        return tr("Votre compte n'a pas accès à cette ressource (produit réservé à certaines communautés).")
    if status_code == 404:
        return tr("Ressource introuvable : le produit ou le job n'existe plus (un job expire après sa durée de rétention).")
    if status_code == 429:
        return tr("Un seul job simultané est autorisé par compte : attendez la fin du job en cours (ou annulez-le).")
    if status_code >= 500:
        hint = tr(
            "Erreur du service (HTTP {}). Réessayez plus tard ; si elle persiste, copiez la "
            "requête et la réponse ci-dessous pour la signaler."
        ).format(status_code)
        if merge and tables > 1:
            hint += " " + tr(MERGE_HINT).format(tables=tables)
        return hint
    return ""
