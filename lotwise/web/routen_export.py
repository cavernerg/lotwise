"""GET /api/export/{format} (api_formate.md 11): pp-depot.csv, pp-konto.csv, wealthfolio.csv, lotwise.csv (?sprache=de|en), gesamt.zip, belege.zip.
Immer als Anhang. Bei anderer Verbrauchsfolge als fifo steht sie im Dateinamen (`pp-depot-lifo.csv`). CSV bauen sich im Ganzen
(klein), Gesamtexport und ZIP gehen als Datenstrom aus einer eigenen Verbindung. `X-Hinweise: n` zählt, was ein Format verliert.
Passen die Belege nicht in ein ZIP, das sich wieder einspielen lässt, kommen sie in Teilen: GET /api/export/belege nennt die Zahl,
belege.zip?teil=1… liefert sie."""
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response, StreamingResponse

from lotwise import db
from lotwise.ausgabe import export_belege, export_gesamt, export_pp, export_wealthfolio, vorlage_lotwise
from lotwise.kern.buchen import NichtGefunden, Regelverstoss
from lotwise.web.app import belege, lesend, nutzer, oeffne
from lotwise.web.eingaben import Nummer

router = APIRouter()
CSV = "text/csv; charset=utf-8"
CSV_FORMATE = {"pp-depot.csv": export_pp.depot_csv, "pp-konto.csv": export_pp.konto_csv, "wealthfolio.csv": export_wealthfolio.csv_datei,
               "lotwise.csv": vorlage_lotwise.export}   # Lotwise-CSV: Stückelung am Tag, unabhängig von der Folge
OHNE_FOLGE = ("belege.zip", "gesamt.zip", "lotwise.csv")
FORMATE = (*CSV_FORMATE, "gesamt.zip", "belege.zip")


def _datei(name, folge, typ, **kopf):
    stamm, _, endung = name.rpartition(".")
    if folge != "fifo" and name not in OHNE_FOLGE:
        stamm += f"-{folge}"
    return {"media_type": typ, "headers": {"Content-Disposition": f'attachment; filename="{stamm}.{endung}"', **kopf}}


def _strom(app, nutzer_, erzeuger, *args):
    con = oeffne(app, nutzer_)
    try:
        yield from erzeuger(con, *args)
    finally:
        con.close()


@router.get("/api/export/belege")
def belege_teile(con=Depends(lesend), nutzer_=Depends(nutzer)):
    return {"teile": len(export_belege.teile(con, belege(nutzer_)))}


@router.get("/api/export/{format}")
def export(format: str, request: Request, sprache: str = "de", teil: Nummer | None = None, con=Depends(lesend), nutzer_=Depends(nutzer)):
    if format not in FORMATE:
        raise NichtGefunden("Exportformat unbekannt")
    folge = db.einstellung(con, "verbrauchsfolge", "fifo")
    if format in CSV_FORMATE:
        if sprache not in ("de", "en"):
            raise Regelverstoss("Sprache de oder en.", {"sprache": "de oder en"})
        e = vorlage_lotwise.export(con, sprache) if format == "lotwise.csv" else CSV_FORMATE[format](con)
        return Response(e.inhalt, **_datei(format, folge, CSV, **{"X-Hinweise": str(len(e.hinweise))}))
    if format == "gesamt.zip":
        return StreamingResponse(_strom(request.app, nutzer_, export_gesamt.strom), **_datei(format, folge, "application/zip"))
    n = len(export_belege.teile(con, belege(nutzer_)))
    if teil is None and n == 1:
        teil = 1
    if teil is None or not 1 <= teil <= n:              # ohne Angabe nie still nur einen Teil liefern
        raise Regelverstoss(f"Die Belege verteilen sich auf {n} ZIP-Dateien.", {"teil": f"1 bis {n}"})
    name = format if n == 1 else f"belege-teil-{teil}-von-{n}.zip"
    return StreamingResponse(_strom(request.app, nutzer_, export_belege.strom, belege(nutzer_), teil), **_datei(name, "fifo", "application/zip"))
