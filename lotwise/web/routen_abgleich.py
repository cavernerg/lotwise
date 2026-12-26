"""Abgleich mit der Bank (api_formate.md 9). Beim Import schließt dieses Modul den Abgleich an die Nachbewertung an."""
from fastapi import APIRouter, Depends

from lotwise import db, waehrung
from lotwise.abgleich import bank
from lotwise.kern.ableitung import _buchungen, _Papiere
from lotwise.kurse import reihen
from lotwise.web.app import lesend

router = APIRouter()
if bank.nachbewerten not in db.NACHBEWERTUNG:
    db.NACHBEWERTUNG.append(bank.nachbewerten)


def _kurse(con):
    """Kurs heutiger Stückelung -> Kurs in Stückelung am Stichtag."""
    k, pap = reihen.kurs_eur(con), _Papiere(_buchungen(con)[0], [])

    def am(pid, tag):
        x = k(pap.heute(pid), tag)
        return None if x is None else x * float(pap.faktor(pid, tag))
    return am


@router.get("/api/abgleich")
def abgleich(stichtag: str | None = None, depot: str | None = None, con=Depends(lesend)):
    nur = depot
    kurs, isin = _kurse(con), dict(con.execute("SELECT id, isin FROM papier").fetchall())
    stichtage, positionen = [], []
    for depot, tag, dok in bank._berichte(con):
        if (stichtag and tag != stichtag) or (nur and depot != nur):
            continue
        bankkurs = {}
        for pid, n, wert in con.execute("""SELECT papier_id, sum(stueck_e6), sum(marktwert_ct) FROM bestand_bank
                                           WHERE dokument_id = ? AND depot_id = ? AND stichtag = ? AND papier_id IS NOT NULL
                                           GROUP BY papier_id""", (dok, depot, tag)):
            if n and wert:
                bankkurs[pid] = wert / 100 / (n / 10**6)
        zeilen = [dict(r) for r in con.execute("SELECT * FROM abgleich WHERE depot_id = ? AND stichtag = ? ORDER BY papier_id", (depot, tag))]
        summe = {"ok": 0, "hinweis": 0, "abweichung": 0, "quittiert": 0}
        wert_app = 0.0
        for z in zeilen:
            summe[z["status"]] += 1
            k = kurs(z["papier_id"], tag)
            wert_app += (z["app_e6"] or 0) / 10**6 * (k or 0)
            if stichtag:
                pp = bank.frage_zu(con, depot, tag, z["papier_id"])
                positionen.append({"stichtag": tag, "depot": depot, "isin": isin[z["papier_id"]], "bank": z["bank_e6"] / 10**6, "app": z["app_e6"] / 10**6,
                                   "status": z["status"], "ursache": z["ursache"], "kurs_bank": bankkurs.get(z["papier_id"]),
                                   "kurs_app": k, "kursabweichung": z["kursabweichung"], "pruefpunkt_id": pp,
                                   "grund": z["grund"]})
        wert_bank = con.execute("SELECT sum(marktwert_ct) FROM bestand_bank WHERE dokument_id = ? AND depot_id = ? AND stichtag = ?",
                                (dok, depot, tag)).fetchone()[0]
        stichtage.append({"stichtag": tag, "depot": depot, "dokument_id": dok, "positionen": len(zeilen), **summe,
                          "marktwert_bank": None if wert_bank is None else wert_bank / 100, "marktwert_app": round(wert_app, 2)})
    aus = {"stichtage": stichtage, "anzahl": len(positionen) if stichtag else len(stichtage)}
    if not stichtag:
        aus["hinweise"] = waehrung.ungueltige(con)
    if stichtag:
        aus["positionen"] = positionen
    return aus
