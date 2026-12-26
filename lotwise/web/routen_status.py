"""GET /healthz und GET /api/status (api_formate.md 12). Ohne Finanzdaten: nur Zeiten, Zustände, Anzahlen."""
import json
import os
import sqlite3

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from lotwise import db
from lotwise.ausgabe import belegt
from lotwise.einlesen import annahme, nachpruefung, nachtragen, pruefliste, von_selbst
from lotwise.kurse import reihen
from lotwise.web import stoerungen
from lotwise.web.app import konfiguration, lesend, nutzer

router = APIRouter()
NUTZBAR = "('ok','korrigiert','vorlaeufig')"
NAME = "Lotwise"


@router.get("/healthz")
def healthz(konfig=Depends(konfiguration)):
    """Datenpfad les- und schreibbar, Kontendatenbank lesbar, falls schon da. Nur lesend: legt nie etwas an.
    Ohne Anmeldung erreichbar, deshalb nichts über Nutzer."""
    konten = konfig.pfad / "konten.sqlite"
    try:
        if not os.access(konfig.pfad, os.R_OK | os.W_OK | os.X_OK):
            raise OSError
        if konten.exists():
            con = sqlite3.connect(f"{konten.resolve().as_uri()}?mode=ro", uri=True)
            try:
                con.execute("SELECT count(*) FROM sqlite_master").fetchone()
            finally:
                con.close()
    except (OSError, sqlite3.Error):
        return JSONResponse({"ok": False}, status_code=503)
    return {"ok": True}


def _utc(t):
    """Zeitpunkte der Läufe in UTC mit Z (api_formate 0), gleich ob der Schreiber das Z mitgespeichert hat."""
    return t if t is None or t.endswith("Z") else t + "Z"


def _eins(con, sql, *args):
    return con.execute(sql, args).fetchone()[0]


def _letzter(con, muster):
    r = con.execute("SELECT coalesce(ende, start), ergebnis FROM lauf WHERE aufgabe LIKE ? ORDER BY start DESC, id DESC LIMIT 1",
                    (muster,)).fetchone()
    return {"letzter_lauf": _utc(r[0]) if r else None, "ergebnis": r[1] if r else None}


def _abgelehnt(con) -> bool:
    """Hat die Kursquelle den letzten Kurslauf abgelehnt (HTTP 429, zu viele Anfragen)?"""
    r = con.execute("SELECT meldung FROM lauf WHERE aufgabe LIKE 'kurse%' ORDER BY start DESC, id DESC LIMIT 1").fetchone()
    return bool(r and r[0] and json.loads(r[0]).get("abgebrochen") == "429")


def _nachholen(request, con):
    plan = getattr(request.app.state, "zeitplan", None)
    if plan is None:
        return None
    try:
        return plan.nachholen_stand(nutzer(request).id, con)
    except Exception:            # der Status darf daran nie scheitern
        return None


def _meldungen(request):
    """Nur Anzahlen (gestört, wartend, unklar), nie Inhalte; None, wenn Meldungen abgeschaltet sind. Darf nie stören."""
    try:
        from lotwise.meldungen import melder
        from lotwise.web import routen_kurse_tag
        n = nutzer(request)
        s = melder.von_app(request.app).status(n)
        return s and {**s, "kurse_tag": routen_kurse_tag.status(request.app, n)}
    except Exception:
        return None


def _kursstand(con, heute):
    """(jüngster nutzbarer Kurs, Zahl der gehaltenen Papiere mit veraltetem Kurs, siehe reihen.veraltet).
    Je Papier rückwärts über den Schlüssel (papier_id, datum) bis zum ersten nutzbaren Kurs statt zweimal über die ganze
    Tabelle; dasselbe Ergebnis."""
    letzte = f"""SELECT (SELECT k.datum FROM kurs k WHERE k.papier_id = p.id AND k.status IN {NUTZBAR}
                                         ORDER BY k.datum DESC LIMIT 1) d FROM papier p WHERE p.ist_index = 0"""   # ohne Vergleichsindizes
    bis = _eins(con, f"SELECT max(d) FROM ({letzte})")
    return bis, reihen.anzahl_veraltet(con, heute)


@router.get("/api/status")
def status(request: Request, con=Depends(lesend), konfig=Depends(konfiguration)):
    laeufe = [{**dict(r), "start": _utc(r["start"]), "ende": _utc(r["ende"])} for r in con.execute("""SELECT aufgabe, start, ende, ergebnis FROM lauf l WHERE id =
            (SELECT id FROM lauf x WHERE x.aufgabe = l.aufgabe ORDER BY start DESC, id DESC LIMIT 1) ORDER BY aufgabe""")]
    gruende = [x["aufgabe"] for x in laeufe if x["ergebnis"] == "fehler"]
    bis, veraltet = _kursstand(con, konfig.heute)
    je_art = dict(con.execute("SELECT art, count(*) FROM pruefpunkt WHERE status = 'offen' GROUP BY art ORDER BY art").fetchall())
    stichtag = _eins(con, "SELECT max(stichtag) FROM abgleich")
    return {"name": NAME, "zustand": "warnung" if gruende else "ok", "gruende": gruende, "version": konfig.version, "quellcode": konfig.quellcode or None,
            "schema_version": _eins(con, "PRAGMA user_version"), "datenstand": db.datenstand(con),
            "kurse": {"bis": bis, **_letzter(con, "kurse%"), "abgelehnt": _abgelehnt(con), "veraltet": veraltet,
                      "gesperrt": _eins(con, "SELECT count(*) FROM kurs WHERE status = 'gesperrt'"),
                      "nachholen": _nachholen(request, con)},
            "devisen_stand": _eins(con, "SELECT max(datum) FROM devisenkurs WHERE status = 'ok'"),
            "pruefliste": {"offen": sum(je_art.values()), "wartend": pruefliste.wartend(con), "je_art": je_art, "von_selbst": von_selbst.stand(con),
                           "neu_24h": _eins(con, "SELECT count(*) FROM pruefpunkt WHERE status = 'offen' AND erstellt >= "
                                                 "strftime('%Y-%m-%dT%H:%M:%S', 'now', '-1 day')")},
            "abgleich": {"letzter_stichtag": stichtag,
                         "abweichungen": _eins(con, "SELECT count(*) FROM abgleich WHERE stichtag = ? AND status = 'abweichung'", stichtag),
                         "je_depot": belegt.je_depot(con)},
            "eingangsordner": _letzter(con, "eingang%"), "laeufe": laeufe,
            "belege": {"wartend": annahme.wartend(con)}, "nachpruefung": nachpruefung.ergebnis(con),
            "kontobewegungen": nachtragen.status(con),
            "muster": bool(db.einstellung(con, "muster", False)), "entwicklung": konfig.entwicklung, "ki": konfig.ki,
            "meldungen": _meldungen(request), "stoerungen": stoerungen.liste(request.app, nutzer(request))}
