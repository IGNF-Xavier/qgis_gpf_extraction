// Client de l'API d'extraction de la Géoplateforme (OGC API - Processes).

import { API_BASE } from "./config.js";
import { failureLog, redactSecrets } from "./job-log.js";
import { parseAtomEntries, parseJob, parseProcessDetails, parseProcessSummary, parseStoredData } from "./models.js";

// Erreur d'API, avec de quoi rejouer ou signaler la requête telle quelle (jamais le jeton).
export class ApiError extends Error {
  constructor(method, url, status, body, requestBody) {
    super(`${method} ${url} -> HTTP ${status}`);
    this.method = method;
    this.url = url;
    this.status = status;
    this.body = body;
    this.requestBody = requestBody;
  }

  // Texte copiable : requête envoyée + réponse reçue.
  report() {
    const pretty = (text) => {
      try {
        return JSON.stringify(JSON.parse(text), null, 2);
      } catch {
        return text;
      }
    };
    const parts = [`### Requête\n${this.method} ${this.url}`];
    if (this.requestBody !== undefined) parts.push(JSON.stringify(this.requestBody, null, 2));
    parts.push(`\n### Réponse\nHTTP ${this.status}`);
    if (this.body) parts.push(pretty(this.body));
    return parts.join("\n");
  }
}

export class ExtractionApi {
  // `getToken` : fonction renvoyant le jeton Bearer courant ("" si absent).
  constructor({ base = API_BASE, getToken = () => "", fetchImpl = (...a) => fetch(...a) } = {}) {
    this.base = base.replace(/\/$/, "");
    this.getToken = getToken;
    this.fetch = fetchImpl;
  }

  async _request(method, url, { body, accept = "application/json", auth = true } = {}) {
    const headers = { Accept: accept };
    const token = this.getToken();
    if (auth && token) headers.Authorization = `Bearer ${token}`;
    if (body !== undefined) headers["Content-Type"] = "application/json";
    let response;
    try {
      response = await this.fetch(url, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined });
    } catch (cause) {
      const error = new ApiError(method, url, 0, `Requête impossible (réseau ou CORS) : ${cause.message}`, body);
      error.cause = cause;
      throw error;
    }
    if (!response.ok) throw new ApiError(method, url, response.status, await response.text(), body);
    return response;
  }

  async _json(method, url, options) {
    return (await this._request(method, url, options)).json();
  }

  async listProcesses(limit = 200) {
    const data = await this._json("GET", `${this.base}/processes?page=1&limit=${limit}`);
    const items = Array.isArray(data) ? data : data.processes;
    if (!Array.isArray(items)) throw new ApiError("GET", `${this.base}/processes`, 200, "Réponse inattendue");
    return items.map(parseProcessSummary);
  }

  async getProcess(id) {
    return parseProcessDetails(await this._json("GET", `${this.base}/processes/${id}`));
  }

  // Description de la donnée stockée sous-jacente (liste des tables) : lien `describedby`.
  async getStoredData(url) {
    return parseStoredData(await this._json("GET", url));
  }

  async execute(processId, body) {
    return parseJob(await this._json("POST", `${this.base}/processes/${processId}/execution`, { body }));
  }

  async getJob(jobId) {
    return parseJob(await this._json("GET", `${this.base}/jobs/${jobId}`));
  }

  // Une page de la liste des jobs (`page` commence à 1, du plus ancien au plus récent). Le service ne
  // donne pas de total : un lien `next` signale qu'il reste des pages (une page hors limite : HTTP 500).
  async listJobsPage(page = 1, limit = 100) {
    const data = await this._json("GET", `${this.base}/jobs?page=${page}&limit=${limit}`);
    const items = Array.isArray(data) ? data : data.jobs;
    const links = Array.isArray(data.links) ? data.links : [];
    return { jobs: Array.isArray(items) ? items.map(parseJob) : [], hasNext: links.some((link) => link.rel === "next") };
  }

  // Tous les jobs du compte, en suivant les liens `next` (au plus `maxPages` pages, par prudence).
  async listAllJobs({ limit = 100, maxPages = 50 } = {}) {
    const all = [];
    for (let page = 1; page <= maxPages; page++) {
      const { jobs, hasNext } = await this.listJobsPage(page, limit);
      all.push(...jobs);
      if (!hasNext || !jobs.length) break;
    }
    return all;
  }

  async getJobResults(jobId) {
    const data = await this._json("GET", `${this.base}/jobs/${jobId}/results`);
    const href = (data.extractData && data.extractData.href) || null;
    return { logs: String(data.logs || ""), extractDataHref: href, raw: data };
  }

  // Journal du traitement d'un job en échec ("" si le service n'en fournit pas), sans le jeton.
  async getJobFailureLog(jobId) {
    try {
      const { logs } = await this.getJobResults(jobId);
      return redactSecrets(logs, this.getToken()).trim();
    } catch (error) {
      if (error instanceof ApiError && error.status === 500) return failureLog(error.body, this.getToken());
      throw error;
    }
  }

  async deleteJob(jobId) {
    await this._request("DELETE", `${this.base}/jobs/${jobId}`);
  }

  // Le jeton n'est joint qu'aux adresses du service lui-même, jamais à un hôte tiers.
  _sameHost(href) {
    try {
      return new URL(href).origin === new URL(this.base).origin;
    } catch {
      return false;
    }
  }

  _downloadInit(href, method = "GET") {
    const token = this.getToken();
    return { method, headers: token && this._sameHost(href) ? { Authorization: `Bearer ${token}` } : {} };
  }

  // Le lien `extractData` renvoie un flux Atom listant les fichiers. Le flux et les fichiers
  // exigent le jeton (HTTP 403 sans lui).
  async resolveDownloadFiles(extractDataHref) {
    const response = await this._request("GET", extractDataHref, {
      accept: "application/atom+xml",
      auth: this._sameHost(extractDataHref),
    });
    return parseAtomEntries(await response.text());
  }

  // Réponse d'un fichier de résultat, pour l'enregistrer (un simple lien ne porterait pas le jeton).
  async fetchFile(href) {
    let response;
    try {
      response = await this.fetch(href, this._downloadInit(href));
    } catch (cause) {
      throw new ApiError("GET", href, 0, `Requête impossible (réseau ou CORS) : ${cause.message}`);
    }
    if (!response.ok) throw new ApiError("GET", href, response.status, await response.text());
    return response;
  }

  // Taille d'un fichier de résultat, si le serveur l'expose (best-effort : null sinon).
  async fileSize(href) {
    try {
      const response = await this.fetch(href, this._downloadInit(href, "HEAD"));
      const length = response.ok ? response.headers.get("content-length") : null;
      return length ? Number(length) : null;
    } catch {
      return null;
    }
  }

  // Petit fichier JSON de métadonnées (extraction.json) : null en cas d'échec.
  async fetchJson(href) {
    try {
      const response = await this.fetch(href, this._downloadInit(href));
      return response.ok ? await response.json() : null;
    } catch {
      return null;
    }
  }
}

// Libellé lisible d'une erreur pour la boîte de dialogue, avec les pistes observées en conditions réelles.
// Conseil selon le code HTTP : même règle que `gpf_extraction/core/api_errors.py` (plugin), seule la
// manière de se reconnecter diffère (jeton collé ici, configuration d'authentification QGIS là-bas).
export function describeApiError(error, context = {}) {
  if (!(error instanceof ApiError)) return String(error && error.message ? error.message : error);
  const { status } = error;
  if (status === 0) return `${error.body} Vérifiez la connexion réseau (proxy, pare-feu).`;
  if (status === 400) return "Le service a jugé la requête invalide : le détail est dans la réponse ci-dessous.";
  if (status === 401) return "Jeton refusé ou expiré : collez-en un nouveau (section Connexion).";
  if (status === 403) return "Votre compte n'a pas accès à cette ressource (produit réservé à certaines communautés).";
  if (status === 404) return "Ressource introuvable : le produit ou le job n'existe plus (un job expire après sa durée de rétention).";
  if (status === 429) return "Un seul job simultané est autorisé par compte : attendez la fin du job en cours (ou annulez-le).";
  if (status >= 500) {
    let hint = `Erreur du service (HTTP ${status}). Réessayez plus tard ; si elle persiste, copiez la requête et la réponse ci-dessous pour la signaler.`;
    if (context.merge && context.tables > 1) {
      hint +=
        ` Piste : ${context.tables} tables sont demandées avec « Fusionner toutes les tables en un seul fichier ». ` +
        "Un refus (HTTP 500) avait été constaté le 2026-09-01 avec cette option à 59 tables (non reproduit depuis). " +
        "Essayez sans fusion ou avec moins de tables.";
    }
    return hint;
  }
  return `Le service a refusé la requête (HTTP ${status}).`;
}
