"""Neuprüfung: einmalige Nachzüge laufen je Konto genau einmal, nur wenn das Konto von einer Fassung unterhalb der des
Schritts kommt; bei jeder späteren Fassung nicht noch einmal. Bewusst jedes Mal: Papiere offener Kapitaltransaktionen
nachtragen, Belege offener Fragen neu entscheiden, nicht erkannte Schreiben neu lesen, eine Nachbewertung."""
import pytest

from lotwise.einlesen import nachpruefung
from tests.muster.depot import dokument, leere_db

NACHZUEGE = {"einstand_pruefen": 7, "wahldividende_tag_pruefen": 8, "bankkurse_je_zeitraum": 9,
             "angeglichene_heilen": 10, "steuer_ohne_ertrag": 10, "historie_neu_holen": 10, "devisenkurs_richtung": 10,
             "fragliche_buchungen": 11, "kontobewegungen_nachtragen": 20, "kontobewegungen_nachlesen": 21,
             "anleihekurse_wealthfolio": 22, "kaufdatum_getrennt": 23, "zweimal_gebucht": 24}


@pytest.mark.parametrize("alt", [0, 6, 7, 8, 9, 10, 11, 15, 19, 20, 21, 22, 23, 24])
def test_nachzug_nur_von_einer_aelteren_fassung(tmp_path, monkeypatch, alt):
    con = leere_db(tmp_path / "n.sqlite")
    dokument(con, 1)
    con.execute("UPDATE einstellung SET wert = ? WHERE schluessel = 'regeln_fassung'", (str(alt),))
    con.commit()
    gelaufen = []
    for name in NACHZUEGE:
        monkeypatch.setattr(nachpruefung, name, lambda c, name=name: gelaufen.append(name))
    nachpruefung.lauf(con)
    soll = [n for n, f in sorted(NACHZUEGE.items(), key=lambda x: x[1]) if alt < f]      # aufsteigend, Lücken in der Zählung stören nicht
    assert gelaufen == soll
    nachpruefung.lauf(con)                                                   # und genau einmal
    assert gelaufen == soll and nachpruefung.REGELN_FASSUNG == max(NACHZUEGE.values())
    con.close()


def test_von_fassung_9_laufen_die_schritte_einmal_und_der_reihe_nach(tmp_path, monkeypatch):
    con = leere_db(tmp_path / "n.sqlite")
    dokument(con, 1)
    con.execute("UPDATE einstellung SET wert = '9' WHERE schluessel = 'regeln_fassung'")
    con.commit()
    gelaufen = []
    for name in NACHZUEGE:
        monkeypatch.setattr(nachpruefung, name, lambda c, name=name: gelaufen.append(name))
    for _ in range(2):
        nachpruefung.lauf(con)
    assert gelaufen == ["angeglichene_heilen", "steuer_ohne_ertrag", "historie_neu_holen", "devisenkurs_richtung", "fragliche_buchungen",
                        "kontobewegungen_nachtragen", "kontobewegungen_nachlesen", "anleihekurse_wealthfolio", "kaufdatum_getrennt",
                        "zweimal_gebucht"]
    con.close()
