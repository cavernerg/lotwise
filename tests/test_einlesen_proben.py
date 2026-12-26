"""Proben und „Beleg stimmt“: `soll` ist immer der errechnete Wert, sobald die Felder da sind; null nur mit
dem Namen des fehlenden Felds. Geht eine Probe nicht auf, bucht die Antwort nur mit `trotzdem: true`; fehlende Pflichtfelder nie."""
import pytest

from lotwise.einlesen import annahme, antworten
from lotwise.kern import buchen
from lotwise.kern.buchen import Konflikt
from lotwise.lesen import leser_ertrag, textgewinnung
from tests import test_einlesen_muster as m
from tests.muster import depot as muster, pdf

POLA = dict(stueck="90,000000", wkn="ZZPOLA", isin="ZZ00POLA0004", name=("POLARSTERN SOFTWARE INC. REGISTERED SHARES",),
            je=("Dividende pro Stück", "0,5800000000 USD"), rechts=(("Zahlbar", "10.12.2026"), ("Ex-Tag", "04.12.2026"), ("Geschäftsjahr", "2026")),
            geld=(("Bruttoertrag", "52,20 USD"), ("15,0000000 % Ausländische Quellensteuer", "- 7,83 USD"), ("Kapitalertragsteuer (KESt)", "- 5,22 USD"),
                  ("Solidaritätszuschlag auf KESt", "- 0,28 USD")), datum="11. Dezember 2026", depot="999 9999999 01")


def pola(netto="36,97 EUR", umrechnung=("USD", "1,0512000000")):
    return pdf.ertrag(**POLA, umrechnung=umrechnung, wert=("Gutschrift mit Wert", "10.12.2026", netto),
                      konto_satz=f"Wir überweisen den Betrag von {netto} auf Ihr Konto 9999999 00.")


def netto_probe(seiten):
    e = leser_ertrag.lesen(textgewinnung.text(pdf.pdf(seiten)))
    return next(p for p in e["proben"] if p["name"] == "netto")


def test_netto_probe_rechnet_ueber_den_devisenkurs():
    assert netto_probe(pola()) == {"name": "netto", "soll": "36.97", "ist": "36.97", "ok": True, "abweichung": "0.00", "toleranz": "0.01"}
    p = netto_probe(pola("36,99 EUR"))
    assert (p["soll"], p["ist"], p["ok"], p["abweichung"]) == ("36.97", "36.99", False, "0.02")


def test_netto_probe_ohne_kurs_nennt_das_fehlende_feld():
    p = netto_probe(pola(umrechnung=None))
    assert (p["soll"], p["ok"], p["fehlt"]) == (None, False, "devisenkurs")


@pytest.fixture
def beleg(tmp_path):
    con = m.leer(tmp_path / "x.sqlite")
    r = annahme.einreichen(con, [("a.pdf", m.datei(m.abrechnung(urteil="pruefen", gruende=["Rechenprobe: endbetrag"], proben_ok=False)))],
                           tmp_path / "b", lesen=m.lesen)["dateien"][0]
    yield con, r["pruefpunkte"][0]["id"], r["dokument_id"]
    con.close()


@pytest.mark.parametrize("antwort", ["beleg_stimmt"])
def test_beleg_stimmt_bucht_nur_mit_trotzdem(beleg, antwort):
    con, pid, dok = beleg
    with pytest.raises(Konflikt) as k:
        antworten.antworten(con, pid, antwort)
    assert k.value.grund == "probe_offen" and k.value.daten["proben"][0]["name"] == "endbetrag"
    assert con.execute("SELECT count(*) FROM buchung").fetchone()[0] == 0
    a = antworten.antworten(con, pid, antwort, {"trotzdem": True})
    b = buchen.als_api(con, a["buchungen"][0])
    assert b["netto"] == 1029.9 and "Summe im PDF, endbetrag" in b["notiz"]
    assert "1029.90" not in b["notiz"]      # wie überall mit Komma
    assert "endbetrag" in str(a["pruefpunkt"]["daten"]["bestaetigte_proben"])


def test_fehlendes_pflichtfeld_auch_nicht_mit_trotzdem(tmp_path):
    con = m.leer(tmp_path / "x.sqlite")
    e = m.abrechnung(urteil="pruefen", gruende=["fehlt: kurswert"])
    e["fehlend"] = ["kurswert"]
    r = annahme.einreichen(con, [("a.pdf", m.datei(e))], tmp_path / "b", lesen=m.lesen)["dateien"][0]
    with pytest.raises(Konflikt) as k:
        antworten.antworten(con, r["pruefpunkte"][0]["id"], "so_buchen", {"trotzdem": True})
    assert k.value.grund == "probe_offen" and k.value.daten["fehlend"] == ["kurswert"]
