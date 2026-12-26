"""Nachweis: Die Neuprüfung mit allen einmaligen Schritten übersteht einen zweiten Durchlauf ohne Doppelwirkung.

Ein Testmodul, das `zweiter_durchlauf` importiert, bekommt ihn für jede seiner Neuprüfungen: Nach dem Lauf läuft auf einer KOPIE der
Datenbank dieselbe Neuprüfung noch einmal ab derselben alten Fassung (wie nach dem Rückschritt auf ein älteres Image und dem nächsten
Update). Danach muss jede Tabelle gleich sein, auch der Verlauf. Der Test selbst merkt davon nichts."""
import pytest

from lotwise import db
from lotwise.ausgabe.export_gesamt import BETRIEB, tabellen
from lotwise.einlesen import nachpruefung


def inhalt(con):
    aus = {t: sorted((tuple(r) for r in con.execute(f'SELECT * FROM "{t}"')), key=repr) for t in tabellen(con) if t not in ("lauf", "einstellung")}
    aus["einstellung"] = sorted(tuple(r) for r in con.execute("SELECT schluessel, wert FROM einstellung")
                                if r[0] not in (*BETRIEB, "datenstand"))
    return aus


@pytest.fixture(autouse=True)
def zweiter_durchlauf(monkeypatch, tmp_path_factory):
    echt = nachpruefung.lauf

    def lauf(con, *a, **kw):
        alt = db.einstellung(con, "regeln_fassung", 0)
        aus = echt(con, *a, **kw)
        if aus is None:
            return aus
        kopie = tmp_path_factory.mktemp("zweiter") / "depot.sqlite"
        con.execute("VACUUM INTO ?", (str(kopie),))
        k = db.oeffnen(kopie)
        k.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES ('regeln_fassung', ?)", (str(alt),))
        vorher = inhalt(k)
        echt(k, **{n: w for n, w in kw.items() if n in ("ordner", "lesen")})
        nachher = inhalt(k)
        k.close()
        anders = {t: ([z for z in vorher[t] if z not in nachher[t]][:3], [z for z in nachher[t] if z not in vorher[t]][:3])
                  for t in vorher if vorher[t] != nachher[t]}
        assert anders == {}, "zweiter Durchlauf der Neuprüfung mit Doppelwirkung"
        return aus
    monkeypatch.setattr(nachpruefung, "lauf", lauf)
