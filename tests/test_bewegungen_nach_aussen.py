"""Was nach außen und bei „Beträge verbergen“ von einer Zeile bleibt: der Vorgang nur bei sicher erkannten Wertpapier- und
Bankvorgängen, sonst eine allgemeine Bezeichnung; gekürzt werden gültige IBAN und erkennbare Kontonummern, nie eine
Wertpapierkennung. Alles erfunden; IBAN und Kennungen entstehen zur Laufzeit."""
import pytest

from lotwise.einlesen import bewegungen
from tests.muster import kontobewegungen as kb

WEITER = "Erika Geheim Miete"


def _b(kategorie, vorgang, wertpapier=0, text=None):
    return {"id": 1, "nummer": "999999903", "buchungstag": "2026-01-01", "valuta": None, "vorgang": vorgang, "text": text or vorgang,
            "art": "sonstiges", "wertpapier": wertpapier, "waehrung": "EUR", "betrag_kw": 1, "betrag_ct": 1, "saldo_kw": 1,
            "bankkategorie": kategorie, "gegenpartei": None, "notiz": None, "schluessel": "a|1"}


@pytest.mark.parametrize("kategorie, wertpapier", [("zahlungsverkehr", 0), ("uebertrag", 0), ("devisen", 0), ("auszahlung", 0),
                                                   ("scheck", 0), ("sorten", 0), (None, 0), ("ganz_neu", 0), ("storno_sonst", 1),
                                                   ("depotentgelt", 1), ("ganz_neu", 1)])
def test_unsichere_art_zeigt_nur_eine_allgemeine_bezeichnung(kategorie, wertpapier):
    for vorgang in (f"AUSL.ZAHL. {WEITER}", f"STORNO {WEITER}", f"{WEITER} 12 - Verwaltung"):
        o = bewegungen.oeffentlich(_b(kategorie, vorgang, wertpapier))
        assert o["vorgang"] and "Geheim" not in str(o), o


@pytest.mark.parametrize("kategorie, vorgang, wertpapier", [
    ("kauf", "WERTPAPIER-KAUF", 1), ("ertrag", "ZINSEN/DIVIDENDEN/ERTRAEGE", 1), ("abschluss", "Saldo der Abschlussposten", 0),
    ("depotentgelt", "Wertpapier-Depot 999 9999999 01 Basispreis", 1), ("storno_sonst", "STORNO Wertpapier-Depot 999 9999999 01 Basispreis", 1)])
def test_sichere_art_zeigt_den_vorgang(kategorie, vorgang, wertpapier):
    assert bewegungen.oeffentlich(_b(kategorie, vorgang, wertpapier))["vorgang"].startswith(vorgang[:12])


def _isin(land, kern):
    """Erfundene Wertpapierkennung mit gültiger Prüfziffer."""
    ziffern = "".join(str(int(ch, 36)) for ch in land + kern)
    s = sum(sum(divmod(int(z) * (2 if i % 2 == 0 else 1), 10)) for i, z in enumerate(reversed(ziffern)))
    return f"{land}{kern}{-s % 10}"


@pytest.mark.parametrize("kuerzen", [bewegungen.kurz, bewegungen.ohne_nummern])
def test_wertpapierkennungen_bleiben(kuerzen):
    for land in ("ZZ", "DE", "FR", "LU", "IE", "NL", "GB", "CH", "AT", "BE"):
        for kern in ("000999000", "00ZZ99990", "999999999"):
            isin = _isin(land, kern)
            for text in (f"KAUF {isin} BIRNE HOTELWERKE 2026", f"KAUF {isin} 1234 5678 9012 3456", f"ISIN {isin}", f"{isin}BEISPIEL"):
                assert isin in kuerzen(text), (text, kuerzen(text))


@pytest.mark.parametrize("kuerzen", [bewegungen.kurz, bewegungen.ohne_nummern])
def test_gueltige_iban_und_kontonummern_werden_gekuerzt(kuerzen):
    voll = kb.iban("9999999 05")
    lesbar = " ".join(voll[i:i + 4] for i in range(0, len(voll), 4))
    for text in (f"an {voll} Miete", f"an {lesbar} Miete", f"{voll}Miete", f"IBAN {voll[:-1]}7", f"IBAN: {lesbar[:-1]}7 Rest"):
        k = kuerzen(text)
        assert voll[4:12] not in k.replace(" ", "") and "99999" not in k and "…" in k, k
    assert kuerzen(f"an {lesbar} Miete") == f"an …{voll[-4:]} Miete"
    assert "9999999" not in kuerzen("FIL/DEPOT-NR: 999/999999901BEISPIEL")


def _iban(land, bban):
    zahl = "".join(str(int(ch, 36)) for ch in bban + land + "00")
    return f"{land}{98 - int(zahl) % 97:02d}{bban}"


def test_iban_anderer_laender():
    for land, bban in (("AT", "9999900000099999"), ("NL", "ZZZZ0999999999"), ("CH", "99999000000099999"), ("GB", "ZZZZ99999999999999"),
                       ("FR", "99999999990000000099999"), ("LU", "9990000099999999")):
        voll = _iban(land, bban)
        assert bewegungen.kurz(f"an {voll} Miete") == f"an …{voll[-4:]} Miete", voll
