"""Nachweis für den Gesamtexport über den echten Rückweg (einlesen/datei_gesamt.py).

`wiederherstellen_und_vergleichen(env, ordner)` exportiert das Depot des Nutzers `muster` aus der App `env`, spielt es mit
datei_gesamt.einspielen in eine leere zweite App (Ordner `ordner`) und gibt beide Antworten von GET /api/depot zurück, dazu den
Kopf des Exports. Gleich bis auf `datenstand`, der nach dem Einspielen immer höher ist als im Export."""
import io
import json
import zipfile

from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.ausgabe import export_gesamt
from lotwise.einlesen import datei_gesamt


def depot_antwort(env, nutzer="muster") -> bytes:
    with TestClient(ms.app(env), base_url=env["LOTWISE_BASIS_URL"], headers=ms.kopfzeilen(env, nutzer=nutzer)) as c:
        r = c.get("/api/depot")
        assert r.status_code == 200
        return r.content


def ohne_datenstand(roh) -> dict:
    d = json.loads(roh)
    d.pop("datenstand")
    return d


def kopf(roh) -> dict:
    return json.loads(zipfile.ZipFile(io.BytesIO(roh)).read(export_gesamt.KOPF))


def wiederherstellen_und_vergleichen(env, ordner):
    quelle = db.oeffnen(ms.datenbank(env))
    try:
        roh = b"".join(export_gesamt.strom(quelle))
    finally:
        quelle.close()
    ziel_env = ms.umgebung(ordner, muster=False, basis_url=env["LOTWISE_BASIS_URL"])
    ziel = ms.datenbank(ziel_env)
    for datei in ziel.parent.glob("depot.sqlite*"):
        datei.unlink()
    con = db.oeffnen(ziel)   # frisch: Schema, keine Depot-Zeile
    try:
        datei_gesamt.einspielen(con, roh)
    finally:
        con.close()
    return depot_antwort(env), depot_antwort(ziel_env), kopf(roh)
