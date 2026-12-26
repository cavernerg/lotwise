"""Abrufe nach außen ohne Weiterleitungen: geprüft ist nur die erste Adresse, eine Weiterleitung könnte auf einen Rechner im
eigenen Netz zeigen. Ein 3xx kommt als urllib.error.HTTPError an. Die Kursquellen (Yahoo: Kurse und Suche, EZB) antworten ohne
Umweg, geprüft am 2026-12-22."""
import urllib.request


class KeineUmleitung(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


def oeffne(anfrage, timeout):
    """Wie urllib.request.urlopen, folgt aber keiner Weiterleitung."""
    return urllib.request.build_opener(KeineUmleitung).open(anfrage, timeout=timeout)
