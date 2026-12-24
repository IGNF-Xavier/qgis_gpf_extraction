#! python3  # noqa: E265

"""Journal d'un job d'extraction en échec, lu dans la réponse d'erreur du service.

Pour un job en échec, `GET /jobs/{id}/results` répond HTTP 500 (« Job en erreur ») et place le
journal du traitement dans le champ `detail` de cette erreur (`{type, title, status, detail}`).

Même règle que `web/js/job-log.js`.
"""

from __future__ import annotations

import json
import re
from gpf_extraction.core.i18n import tr, tr_noop

MASK = tr_noop("[jeton masqué]")

# Le journal vient du serveur : par précaution, tout ce qui ressemble à un jeton est masqué
# avant affichage ou copie.
_SECRETS = (
    (re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]*", re.ASCII), MASK),
    (re.compile(r"\b(Bearer|Basic)(\s+)[A-Za-z0-9._~+/=-]{16,}", re.IGNORECASE), r"\1\2" + MASK),
    (
        re.compile(r"((?:access|refresh|id)_token[\"']?\s*[=:]\s*[\"']?)[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE),
        r"\1" + MASK,
    ),
)


def redact_secrets(text: str) -> str:
    """Le texte, jetons d'authentification masqués."""
    for pattern, replacement in _SECRETS:
        text = pattern.sub(replacement.replace(MASK, tr(MASK)), text)
    return text


def one_entry_per_line(text: str) -> str:
    """Le service écrit les lignes du traitement dans une liste JSON, sur une seule ligne :
    une entrée par ligne. Le reste du texte est inchangé."""
    lines = []
    for line in text.split("\n"):
        entries = None
        if line.startswith("["):
            try:
                entries = json.loads(line)
            except ValueError:
                pass
        if isinstance(entries, list) and all(isinstance(entry, str) for entry in entries):
            lines.extend(entries)
        else:
            lines.append(line)
    return "\n".join(lines)


def failure_log(body: bytes) -> str:
    """Journal contenu dans le corps de l'erreur : son `detail`, à défaut le corps tel quel.

    Chaîne vide si le corps est vide.
    """
    text = (body or b"").decode("utf-8", "replace")
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, dict) and data.get("detail"):
        detail = data["detail"]
        text = detail if isinstance(detail, str) else json.dumps(detail, indent=2, ensure_ascii=False)
    return redact_secrets(one_entry_per_line(text.strip()))
