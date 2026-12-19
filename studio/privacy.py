"""Privacy hardening for the Qt app: no network, no disk caches, screen capture protection, the developer switch.

Nothing here ever connects anywhere. QML can only load the app's own files and its in-memory image providers.
"""

import os

from PySide6.QtCore import QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkProxyFactory, QNetworkRequest
from PySide6.QtQml import QQmlAbstractUrlInterceptor, QQmlNetworkAccessManagerFactory

# REDACTSTUDIO_DEV=1: a developer run. Screen capture protection is OFF for this run only (so screenshots can be
# taken for testing). It never changes settings.json; a normal start is always protected (unless turned off in
# Settings).
DEV = os.environ.get("REDACTSTUDIO_DEV") == "1"

ALLOWED_SCHEMES = {"file", "qrc", "image"}  # the app's own files and its image providers (memory only)


def harden_environment():
    """Before Qt starts: no shader or QML caches on disk, the plain control style, no network proxies."""
    os.environ["QT_DISABLE_SHADER_DISK_CACHE"] = "1"
    os.environ["QML_DISABLE_DISK_CACHE"] = "1"
    os.environ["QT_QUICK_CONTROLS_STYLE"] = "Basic"
    for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        os.environ.pop(name, None)


class LocalOnly(QQmlAbstractUrlInterceptor):
    """Every URL QML asks for (images, fonts, components...) must be a bundled file or an image provider.
    Anything else (http, https, ftp, data...) becomes an empty URL, so it is never loaded."""

    def __init__(self):
        super().__init__()
        self.blocked = []

    def intercept(self, url, kind):
        if url.isEmpty() or (url.scheme().lower() in ALLOWED_SCHEMES and not is_remote_file(url)):
            return url
        self.blocked.append(url.toString())
        return QUrl()


def is_remote_file(url: QUrl) -> bool:
    """A file: URL on another computer (file://server/share/..., or a \\\\server\\share path inside it): loading it
    would make Windows contact that computer (and send the user's sign-in). QML only ever needs the app's own files:
    the user's photos reach it through the in-memory image providers, never as file: URLs."""
    if url.scheme().lower() != "file":
        return False
    if url.host():
        return True
    local = url.toLocalFile().replace("\\", "/")
    return local.startswith("//")


class NoNetwork(QNetworkAccessManager):
    """QML's network manager: every request fails at once, before any connection is made."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.refused = 0

    def createRequest(self, op, request, data=None):
        self.refused += 1
        # An unknown scheme: Qt answers with an error straight away and opens no socket
        return super().createRequest(op, QNetworkRequest(QUrl("refused:")), None)


class NoNetworkFactory(QQmlNetworkAccessManagerFactory):
    def __init__(self):
        super().__init__()
        self.made = []

    def create(self, parent):
        manager = NoNetwork(parent)
        self.made.append(manager)
        return manager


def protect_engine(engine):
    """Install both locks on a QQmlApplicationEngine. Returns them (keep them alive)."""
    # No proxy for anything in the app (not only QML), and never the system's proxy settings (a proxy script would be
    # fetched from the network)
    QNetworkProxyFactory.setUseSystemConfiguration(False)
    QNetworkProxy.setApplicationProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
    interceptor = LocalOnly()
    factory = NoNetworkFactory()
    engine.addUrlInterceptor(interceptor)
    engine.setNetworkAccessManagerFactory(factory)
    return interceptor, factory


# ---------- screen capture protection (studio.platform) ----------


def block_captures(window, on):
    """Keep this window out of screenshots and screen recordings (on), or let them see it (off).
    Returns "excluded", "black", "off" or None (not possible). See studio.platform."""
    from .platform import current

    return current.block_captures(window, on)


def use_own_taskbar_button():
    """Windows: the taskbar shows our icon, not Python's. (macOS: nothing to do.)"""
    from .platform import current

    current.app_identity()
