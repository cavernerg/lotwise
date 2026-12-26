"""GET /api/depot (api_formate.md 3): fertige gzip-Antwort aus dem Speicher, 304 bei gleichem ETag."""
from fastapi import APIRouter, Depends, Request, Response

from lotwise import db
from lotwise.ausgabe import depot_json
from lotwise.web.app import konfiguration, lesend, nutzer

router = APIRouter()


def _passt(kopf, etag):
    if kopf is None:
        return False
    return any(t.strip().removeprefix("W/") in (etag, "*") for t in kopf.split(","))


@router.get("/api/depot")
def depot(request: Request, con=Depends(lesend), konfig=Depends(konfiguration), nutzer_=Depends(nutzer)):
    """Zwischenspeicher und ETag je Nutzer: ein ETag eines anderen Kontos passt nie (gleicher Browser nach Kontowechsel)."""
    speicher = request.app.state.depot_json
    heute = konfig.heute
    etag = depot_json.etag(db.datenstand(con), konfig.version, nutzer_.id, heute)
    kopf = {"ETag": etag, "Cache-Control": "no-cache", "Vary": "Cookie"}
    if _passt(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=kopf)
    fertig = speicher.get(nutzer_.id)
    if fertig is None or fertig[0] != etag:
        with request.app.state.depot_json_sperre:      # eine nach der anderen: gleichzeitige Anfragen (zwei Tabs) rechnen einmal, der Speicher reicht für eine
            fertig = speicher.get(nutzer_.id)
            if fertig is None or fertig[0] != depot_json.etag(db.datenstand(con), konfig.version, nutzer_.id, heute):
                fertig = speicher[nutzer_.id] = depot_json.antwort(con, konfig.version, nutzer_.id, heute)
    return Response(fertig[1], media_type="application/json",
                    headers={**kopf, "ETag": fertig[0], "Content-Encoding": "gzip", "Vary": "Cookie, Accept-Encoding"})
