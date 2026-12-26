"""Kein Leser stürzt ab: Jeder Musterbeleg nur mit seinem Anker, nach jeder Zeile abgeschnitten und mit je
einer fehlenden Zeile ergibt `gelesen` mit einem Urteil, nie einen Absturz. Läuft auf dem Text, ohne Kindprozess."""
import pytest

from lotwise.lesen import kind, textgewinnung
from tests.muster import pdf
from tests.test_lesen_bestand import POS
from tests.test_lesen_ertraegnis import ABSCHNITTE
from tests.test_lesen_ertrag import EUR_DIV
from tests.test_lesen_konto import ERTRAG, KAUF, KO, auszug

MUSTER = {"abrechnung": pdf.abrechnung(), "zusammenfassung": pdf.abrechnung(zusammenfassung=True, teile=[
              ("09:15", "1111111111", "40", "25,50", "1.020,00", "1.030,51")]),
          "dividende": pdf.ertrag(), "dividende_eur": pdf.ertrag(**EUR_DIV), "kontoauszug": auszug(KAUF, ERTRAG, KO),
          "bestand": pdf.bestand(POS), "ertraegnis": pdf.ertraegnis(ABSCHNITTE), "ankuendigung": pdf.ankuendigung(),
          "rueckzahlung": pdf.ankuendigung_rueckzahlung(), "vorabpauschale": pdf.ertrag(
              titel="Vorabpauschale", je=("Vorabpauschale Jahreswert (p.St.)", "0,5000000000 EUR"), umrechnung=None, wert=None,
              geld=(), steuer=(), konto_satz=None)}


def _varianten(t):
    z = t.zeilen
    yield "nur_erste", z[:1]
    for i in range(len(z)):
        yield f"bis_{i}", z[:i + 1]
        yield f"ohne_{i}", z[:i] + z[i + 1:]


@pytest.mark.parametrize("name", sorted(MUSTER))
def test_leser_stuerzen_nie_ab(name):
    t = textgewinnung.text(pdf.pdf(MUSTER[name]))
    for was, zeilen in _varianten(t):
        x = textgewinnung.Text(zeilen, t.technik, t.seiten, t.textweg, t.erzeuger)
        typ, e = kind._ein_beleg(x)           # wirft nie
        assert e is None or e["urteil"] in ("sicher", "pruefen", "unlesbar"), (name, was)


def test_nur_der_anker_ist_pruefen():
    x = textgewinnung.Text([(1, 1, "Abrechnung: Kauf von Wertpapieren", (0, 0, 1, 1))], "C", 1, "normal", "XEP 4.28.759")
    typ, e = kind._ein_beleg(x)
    assert typ == "wertpapierabrechnung" and e["urteil"] in ("pruefen", "unlesbar")
