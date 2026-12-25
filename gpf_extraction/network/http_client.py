"""Client HTTP synchrone unique, partagé par tout le plugin.

Toute la logique d'accès réseau transite par cette classe : les modules
`core` ne connaissent que ce client, jamais `QNetworkAccessManager`
directement. Repris du pattern déjà utilisé dans le plugin `gpf_validation`
de l'auteur (`network/http_client.py`), lui-même inspiré des principes du
plugin officiel QGIS Géoplateforme (`geoplateforme/toolbelt/network_manager.py`) :
injection de l'authentification via `QgsApplication.authManager()`.

Notes d'implémentation :
- `QgsNetworkAccessManager.instance()` renvoie une instance par thread
  depuis QGIS >= 3.6 ; il est donc sûr d'appeler ce client aussi bien
  depuis le thread GUI que depuis une tâche d'arrière-plan (`QgsTask`).
- Les appels restent synchrones (boucle d'événements locale), ce qui est
  acceptable ici car ils sont systématiquement de courte durée (le
  téléchargement du résultat final, potentiellement long, passe par
  `download_to_file`, qui délègue à `QgsFileDownloader`).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Union

from qgis.core import QgsApplication, QgsFileDownloader, QgsNetworkAccessManager
from qgis.PyQt.QtCore import QByteArray, QEventLoop, QTimer, QUrl
from qgis.PyQt.QtNetwork import QNetworkReply, QNetworkRequest
from gpf_extraction.core.i18n import tr

#: Délai maximal d'attente d'une réponse, en secondes. Sans ça, une requête
#: qui ne reçoit jamais de réponse (serveur qui ne répond pas, connexion qui
#: reste ouverte sans rien envoyer...) bloque indéfiniment la boucle
#: d'événements locale — et donc toute l'interface de QGIS, ces appels étant
#: synchrones et exécutés sur le thread principal. Constaté en conditions
#: réelles : plusieurs blocages complets de QGIS pendant les tests.
DEFAULT_TIMEOUT_SECONDS = 30


@dataclass
class HttpResponse:
    status_code: int
    body: bytes = b""
    headers: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300


class NetworkClient:
    """Enveloppe fine autour de `QgsNetworkAccessManager` + `QgsAuthManager`."""

    def __init__(self, authcfg: str = ""):
        self._authcfg = authcfg or ""

    # ------------------------------------------------------------------
    # Helpers internes
    # ------------------------------------------------------------------
    def _inject_auth(self, request: QNetworkRequest) -> None:
        if self._authcfg:
            QgsApplication.authManager().updateNetworkRequest(request, self._authcfg)

    @staticmethod
    def _wait(
        reply: QNetworkReply, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    ) -> QNetworkReply:
        loop = QEventLoop()
        reply.finished.connect(loop.quit)

        timed_out = False

        def _on_timeout():
            nonlocal timed_out
            timed_out = True
            reply.abort()  # déclenche `finished`, donc `loop.quit()` aussi

        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(_on_timeout)
        timer.start(max(1, int(timeout_seconds * 1000)))

        loop.exec()  # pas de exec_() : supprimé en PyQt6/Qt6 (QGIS 4)
        timer.stop()

        if timed_out:
            reply.deleteLater()
            raise ConnectionError(
                tr("Délai dépassé ({} s) en attente d'une réponse du serveur.").format(f"{timeout_seconds:.0f}")
            )
        return reply

    @staticmethod
    def _to_response(reply: QNetworkReply) -> HttpResponse:
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        body = bytes(reply.readAll().data())
        headers = {}
        try:
            for key, value in reply.rawHeaderPairs():
                headers[bytes(key).decode("utf-8", "ignore")] = bytes(value).decode(
                    "utf-8", "ignore"
                )
        except Exception:
            pass
        reply.deleteLater()
        return HttpResponse(
            status_code=int(status) if status is not None else 0,
            body=body,
            headers=headers,
        )

    def _build_request(
        self, url: str, headers: Optional[dict] = None, bypass_cache: bool = False
    ) -> QNetworkRequest:
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(b"Accept", b"application/json")
        self._inject_auth(request)
        for key, value in (headers or {}).items():
            request.setRawHeader(
                key if isinstance(key, bytes) else key.encode("utf-8"),
                value if isinstance(value, bytes) else str(value).encode("utf-8"),
            )
        if bypass_cache:
            # QGIS met en cache disque les réponses HTTP par URL, sans tenir
            # compte d'un éventuel `Vary: Accept` du serveur : une ressource
            # à négociation de contenu (ex. Accept différent selon l'appel)
            # peut donc renvoyer une réponse mise en cache pour un tout
            # autre en-tête `Accept` que celui réellement envoyé. Constaté
            # en conditions réelles sur le lien `extractData` du service
            # d'extraction. `AlwaysNetwork` force une requête réseau fraîche.
            request.setAttribute(
                QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork
            )
        return request

    # ------------------------------------------------------------------
    # API publique
    # ------------------------------------------------------------------
    def get(
        self, url: str, headers: Optional[dict] = None, bypass_cache: bool = False
    ) -> HttpResponse:
        request = self._build_request(url, headers, bypass_cache=bypass_cache)
        nam = QgsNetworkAccessManager.instance()
        reply = self._wait(nam.get(request))
        return self._to_response(reply)

    def delete(self, url: str) -> HttpResponse:
        request = self._build_request(url)
        nam = QgsNetworkAccessManager.instance()
        reply = self._wait(nam.sendCustomRequest(request, b"DELETE", QByteArray()))
        return self._to_response(reply)

    def request_json(self, method: str, url: str, payload: dict) -> HttpResponse:
        """Envoie une requête avec un corps JSON (POST / PUT / PATCH)."""
        request = self._build_request(url)
        request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")

        body = QByteArray(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        nam = QgsNetworkAccessManager.instance()
        method_up = method.upper()
        if method_up == "POST":
            reply = nam.post(request, body)
        elif method_up == "PUT":
            reply = nam.put(request, body)
        elif method_up == "PATCH":
            reply = nam.sendCustomRequest(request, b"PATCH", body)
        else:
            raise ValueError(tr("Méthode HTTP JSON non supportée : {}").format(method))
        return self._to_response(self._wait(reply))

    def download_to_file(
        self,
        url: str,
        dest_path: Union[str, Path],
        use_auth: bool = True,
    ) -> Path:
        """Télécharge une ressource (potentiellement volumineuse) vers un fichier.

        Délègue à `QgsFileDownloader`, qui gère le téléchargement en
        streaming (pas de chargement intégral en mémoire).

        :param url: URL à télécharger.
        :type url: str
        :param dest_path: chemin de destination.
        :type dest_path: Union[str, Path]
        :param use_auth: si True, la configuration d'authentification du
            client est appliquée à la requête ; à mettre à False pour les
            liens de stockage objet pré-signés (leur URL contient déjà tout
            ce qu'il faut, et un en-tête d'autorisation supplémentaire les
            ferait échouer), defaults to True.
        :type use_auth: bool, optional

        :raises ConnectionError: en cas d'échec du téléchargement.

        :return: chemin du fichier téléchargé.
        :rtype: Path
        """
        dest_path = Path(dest_path)
        dest_path.parent.mkdir(parents=True, exist_ok=True)

        loop = QEventLoop()
        downloader = QgsFileDownloader(
            url=QUrl(url),
            outputFileName=str(dest_path),
            delayStart=True,
            authcfg=self._authcfg if use_auth else "",
        )
        downloader.downloadExited.connect(loop.quit)

        error_messages: list = []

        def _on_error(messages):
            error_messages.extend(messages)

        downloader.downloadError.connect(_on_error)

        # Filet de sécurité contre un téléchargement qui ne se termine
        # jamais (connexion ouverte sans rien recevoir) : une durée bien
        # plus généreuse que pour les autres appels (`_wait`), un
        # téléchargement volumineux pouvant légitimement prendre plusieurs
        # minutes.
        timed_out = False

        def _on_stall_timeout():
            nonlocal timed_out
            timed_out = True
            loop.quit()

        stall_timer = QTimer()
        stall_timer.setSingleShot(True)
        stall_timer.timeout.connect(_on_stall_timeout)
        stall_timer.start(10 * 60 * 1000)  # 10 minutes

        downloader.startDownload()
        loop.exec()
        stall_timer.stop()

        if timed_out:
            raise ConnectionError(
                tr("Délai dépassé (10 min) en attente de la fin du téléchargement.")
            )
        if error_messages:
            raise ConnectionError("; ".join(str(m) for m in error_messages))

        return dest_path
