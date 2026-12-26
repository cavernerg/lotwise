"""Dateien, die ein KI-Programm schickt, bis ein Werkzeug sie einliest. Der Inhalt läuft nie durch das Gespräch: POST /mcp/datei
(mit dem Zugangsschlüssel) oder POST /mcp/datei/<Einmal-Adresse> (zehn Minuten gültig, genau einmal) legt sie ab und nennt eine
`datei_id`. Die Ablage ist der Ordner <LOTWISE_PFAD>/ki-ablage (nicht /tmp, das ist im Container klein): nie in der nächtlichen
Sicherung oder im Export, weg nach einer halben Stunde und bei jedem Neustart. Jede Datei gehört einem Konto; ein anderes findet sie nicht."""
import hashlib
import secrets
import shutil
import threading
import time
from pathlib import Path

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from lotwise.einlesen.annahme import dateiname
from lotwise.kern.buchen import Konflikt, NichtGefunden, Ungueltig
from lotwise.ki.filter import kennung

DATEI_S, ADRESSE_S = 30 * 60, 10 * 60
JE_KONTO, BYTES_JE_KONTO = 20, 200 * 2**20


class Ablage:
    def __init__(self, ordner: Path, uhr=time.monotonic):
        self.uhr, self.sperre = uhr, threading.Lock()
        self.ordner, self.dateien, self.adressen = ordner, {}, {}
        self.wecker = None

    def _raeumen(self):
        jetzt = self.uhr()
        for i in [i for i, d in self.dateien.items() if d["bis"] <= jetzt]:
            self._weg(i)
        for t in [t for t, (_, bis) in self.adressen.items() if bis <= jetzt]:
            del self.adressen[t]

    def _wecken(self):
        """Abgelaufenes verschwindet auch, wenn niemand mehr etwas aufruft: ein Wecker, solange Dateien liegen."""
        if self.wecker is None and self.dateien:
            self.wecker = threading.Timer(max(0.1, min(d["bis"] for d in self.dateien.values()) - self.uhr()), self._geweckt)
            self.wecker.daemon = True
            self.wecker.start()

    def _geweckt(self):
        with self.sperre:
            self.wecker = None
            self._raeumen()
            self._wecken()

    def _weg(self, i):
        self.dateien.pop(i)["pfad"].unlink(missing_ok=True)

    def legen(self, konto_id, name, daten: bytes, **mehr) -> str:
        """mehr: was zur Datei gehört (Format und Antworten einer Import-Vorschau). Dieselbe Datei noch einmal (jede Seite einer
        Vorschau) behält ihre Nummer und liegt wieder eine halbe Stunde bereit."""
        inhalt = {"konto": konto_id, "name": dateiname(name), "sha": hashlib.sha256(daten).digest(), **mehr}
        with self.sperre:
            self._raeumen()
            for i, d in self.dateien.items():
                if {k: v for k, v in d.items() if k not in ("pfad", "groesse", "bis")} == inhalt:
                    d["bis"] = self.uhr() + DATEI_S
                    return i
            eigene = [d for d in self.dateien.values() if d["konto"] == konto_id]
            if len(eigene) >= JE_KONTO or sum(d["groesse"] for d in eigene) + len(daten) > BYTES_JE_KONTO:
                raise Konflikt("Es liegen schon zu viele hochgeladene Dateien bereit. Lies sie zuerst ein; nach einer halben Stunde "
                               "verschwinden sie von selbst.", grund="ablage_voll")
            self.ordner.mkdir(exist_ok=True)
            i = kennung(secrets.token_bytes(8))
            pfad = self.ordner / i
            try:
                pfad.write_bytes(daten)
            except OSError:
                pfad.unlink(missing_ok=True)
                raise
            self.dateien[i] = {**inhalt, "pfad": pfad, "groesse": len(daten), "bis": self.uhr() + DATEI_S}
            self._wecken()
            return i

    def groesse(self, konto_id, i) -> int:
        """0, wenn sie nicht (mehr) da ist: das sagt dann `holen`."""
        with self.sperre:
            d = self.dateien.get(i)
            return d["groesse"] if d and d["konto"] == konto_id else 0

    def holen(self, konto_id, i) -> dict:
        """{name, daten, …}; eine fremde, abgelaufene und unbekannte Datei sind dasselbe."""
        with self.sperre:
            self._raeumen()
            d = self.dateien.get(i)
            if d is None or d["konto"] != konto_id:
                raise NichtGefunden("Diese Datei liegt nicht (mehr) bereit. Hochgeladene Dateien bleiben eine halbe Stunde; lade sie noch einmal hoch.",
                                    {"datei_id": "unbekannt oder abgelaufen"})
            return {**d, "daten": d["pfad"].read_bytes()}

    def adresse(self, zugang_id) -> str:
        with self.sperre:
            self._raeumen()
            if sum(z == zugang_id for z, _ in self.adressen.values()) >= JE_KONTO:
                raise Konflikt("Es sind schon viele Adressen offen. Nutze sie zuerst.", grund="ablage_voll")
            t = kennung(secrets.token_bytes(32))
            self.adressen[t] = (zugang_id, self.uhr() + ADRESSE_S)
            return t

    def einloesen(self, t):
        """Zugang-Nummer zur Adresse, genau einmal; sonst None."""
        with self.sperre:
            self._raeumen()
            return self.adressen.pop(t, (None, 0))[0]

    def leeren(self):
        with self.sperre:
            if self.wecker is not None:
                self.wecker.cancel()
                self.wecker = None
            self.dateien.clear()
            self.adressen.clear()
            shutil.rmtree(self.ordner, ignore_errors=True)


async def annehmen(anfrage):
    """Endpunkt zu beiden Adressen; Schlüssel, Host, Größe und Typ hat web/schutz.py geprüft."""
    z = anfrage.scope["ki_zugang"]
    if z.recht != "schreiben":
        return JSONResponse(Konflikt("Dieser Zugang darf nur lesen.", grund="nur_lesen").als_json(), status_code=403)
    form = await anfrage.form(max_files=1, max_fields=2)
    try:
        teil = form.get("datei")
        if teil is None or isinstance(teil, str):
            raise Ungueltig("Feld datei mit einer Datei erwartet")
        daten = await teil.read()
        i = await run_in_threadpool(anfrage.app.state.ki_ablage.legen, z.konto_id, teil.filename, daten)
    finally:
        await form.close()
    return JSONResponse({"datei_id": i, "bytes": len(daten), "gueltig_minuten": DATEI_S // 60,
                         "weiter": "beleg_hochladen (PDF, ZIP mit PDF) oder import_vorschau (CSV) mit dieser datei_id aufrufen"}, status_code=201)
