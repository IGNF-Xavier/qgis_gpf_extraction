// Journal d'un job d'extraction en échec : `GET /jobs/{id}/results` répond HTTP 500 (« Job en erreur »)
// et place le journal du traitement dans le champ `detail` de l'erreur.
// Même règle que `gpf_extraction/core/job_log.py` (plugin).

const MASK = "[jeton masqué]";

// Le journal vient du serveur : par précaution, le jeton courant et tout ce qui ressemble à un jeton sont
// masqués avant affichage ou copie.
export function redactSecrets(text, token = "") {
  let out = String(text ?? "");
  if (token) out = out.split(token).join(MASK);
  return out
    .replace(/\beyJ[\w-]+\.[\w-]+\.[\w-]*/g, MASK)
    .replace(/\b(Bearer|Basic)(\s+)[A-Za-z0-9._~+/=-]{16,}/gi, `$1$2${MASK}`)
    .replace(/((?:access|refresh|id)_token["']?\s*[=:]\s*["']?)[A-Za-z0-9._~+/=-]{8,}/gi, `$1${MASK}`);
}

// Le service écrit les lignes du traitement dans une liste JSON, sur une seule ligne : une entrée par ligne.
function oneEntryPerLine(text) {
  return text.split("\n").flatMap((line) => {
    if (!line.startsWith("[")) return [line];
    try {
      const entries = JSON.parse(line);
      return Array.isArray(entries) && entries.every((entry) => typeof entry === "string") ? entries : [line];
    } catch {
      return [line];
    }
  }).join("\n");
}

// Journal contenu dans le corps de l'erreur : son `detail`, à défaut le corps tel quel ("" si vide).
export function failureLog(body, token = "") {
  let text = String(body ?? "");
  try {
    const data = JSON.parse(text);
    if (data && data.detail) text = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail, null, 2);
  } catch {
    /* pas du JSON : corps affiché tel quel */
  }
  return redactSecrets(oneEntryPerLine(text.trim()), token);
}
