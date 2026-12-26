"""Bestandsaufnahme der Kontoauszüge: nur Anzahlen, die Datenbank bleibt unverändert, kein Musterwert in der Ausgabe."""
import hashlib
import json

import kontobestand
from lotwise.einlesen import annahme, depots
from tests import test_einlesen_muster as m

GIRO = "9999999 05"


def _auszug(umsaetze, konto="9999999 03", von="2026-03-01", bis="2026-03-31", nummer="3", alt="1000.00", urteil="sicher"):
    e = m.kontoauszug(umsaetze, konto=konto, von=von, bis=bis, nummer=nummer)
    neu = f"{sum(float(u['betrag']) for u in umsaetze) + float(alt):.2f}"
    e["auszug"].update(saldo_alt=alt, saldo_neu=neu)
    e["proben"] = [{"name": "saldo", "ok": urteil == "sicher"}]
    e["urteil"] = urteil
    for u in umsaetze:
        if u["kategorie"] in ("zahlungsverkehr", "uebertrag"):
            u["text"] = None
    return e


def _privat(tag, betrag):
    return m.umsatz(tag, betrag, "zahlungsverkehr", vorgang="SEPA-Überweisung an")


def _einrichten(con, tmp_path):
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    a1 = _auszug([m.umsatz("2026-01-10", "-4711.13", "depotentgelt"), _privat("2026-01-12", "2500.17")],
                 von="2026-01-01", bis="2026-01-31", nummer="1")
    a2 = _auszug([m.umsatz("2026-02-10", "-4711.13", "depotentgelt")], von="2026-02-01", bis="2026-02-28", nummer="2",
                 alt=a1["auszug"]["saldo_neu"])
    zwischen = _auszug([m.umsatz("2026-02-10", "-4711.13", "depotentgelt")], von="2026-02-01", bis="2026-02-15", nummer="2",
                       alt=a1["auszug"]["saldo_neu"])
    a4 = _auszug([_privat("2026-04-03", "-777.31")], von="2026-04-01", bis="2026-04-30", nummer="4", alt="3131.31")
    unsicher = _auszug([_privat("2026-05-03", "-12.21")], von="2026-05-01", bis="2026-05-31", nummer="5",
                       alt=a4["auszug"]["saldo_neu"], urteil="pruefen")
    giro = [_auszug([_privat("2026-01-05", "3456.78"), _privat("2026-01-06", "-901.23")], konto=GIRO, nummer="1",
                    von="2026-01-01", bis="2026-01-31", alt="55.55")]
    dateien = [(f"{i}.pdf", m.datei(e)) for i, e in enumerate([a1, a2, zwischen, a4, unsicher, *giro])]
    dateien.append(("fassung.pdf", m.datei(a1, salz="x")))
    annahme.einreichen(con, dateien, tmp_path / "b", lesen=m.lesen)


def test_bestand_zaehlt_und_verraet_nichts(tmp_path):
    con = m.leer(tmp_path / "depot.sqlite")
    _einrichten(con, tmp_path)
    con.close()
    datei = tmp_path / "depot.sqlite"
    pruef = hashlib.sha256(datei.read_bytes()).hexdigest()
    aus = kontobestand.bestand(datei)
    assert hashlib.sha256(datei.read_bytes()).hexdigest() == pruef          # nur gelesen
    k1, k2 = aus["konten"]
    assert (k1["konto"], k1["depot"], k1["waehrung"], k1["auszuege"], k1["zeilen"]) == ("konto1", "mit", "EUR", 5, 6)
    assert (k2["konto"], k2["depot"], k2["auszuege"], k2["zeilen"]) == ("konto2", "ohne", 1, 2)
    assert k1["urteil"] == {"pruefen": 1, "sicher": 4} and k1["saldo_probe"] == {"ok": 4, "nicht_ok": 1, "ohne": 0}
    assert k1["kategorien"] == {"depotentgelt": 3, "zahlungsverkehr": 3}
    assert k1["ohne_text"] == {"zahlungsverkehr": 3} and k2["ohne_text"] == {"zahlungsverkehr": 2}
    assert k1["saldensprung"] == 1 and k1["nummernsprung"] == 0 and k1["widerspruch_innen"] == 0 and k1["ueberlappend"] == 1
    assert k1["umsatz_anderswo"] == 1 and k1["bewegung_doppelt"] == 1
    assert k2["zustand"] == {"ignoriert": 1}
    assert aus["fassungen"] == 1 and aus["kontoauszuege"] == 6
    assert aus["konten_mit_depot"] == 1 and aus["konten_ohne_depot"] == 1 and aus["konten_ignoriert"] == 0
    text = json.dumps(aus, ensure_ascii=False)
    for wert in ("4711", "2500", "777", "3456", "901", "9999999", "1000", "3131", "55.55", "Überweisung", "SEPA"):
        assert wert not in text, wert


def test_aufruf_gibt_json_aus(tmp_path, capsys):
    con = m.leer(tmp_path / "depot.sqlite")
    _einrichten(con, tmp_path)
    con.close()
    assert kontobestand.main([str(tmp_path / "depot.sqlite")]) == 0
    assert json.loads(capsys.readouterr().out)["kontoauszuege"] == 6
    assert kontobestand.main([]) == 2
