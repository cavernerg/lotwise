"""Kurse tagsüber von der Datei bis zur Meldung: der echte Leser der Quelle und der ganze Ablauf an einer erfundenen Börse, die je Platz
eine Dateiliste und Minutendateien im Aufbau der echten liefert. Ohne Netz, alles erfunden."""
import datetime as dt
import gzip
import io
import json

import pytest

from lotwise.kurse.tag import deutsche_boerse as quelle, lauf, zustimmung
from tests.test_kurse_tag import tag, um, zeile  # noqa: F401
from tests.test_kurse_tag_boerse import API, zeile as geschaeft
from tests.test_meldungen_daten import _ausgang, lage  # noqa: F401
from tests.test_meldungen_kurs import NORD, WEST, _tag

PLATZ = {k: p for p, k in quelle.KENNUNGEN.items()}


class Boerse:
    """Netz-Attrappe. Eine Datei je Minute bis 14 Minuten vor der Uhr oder bis `steht` (Zeitpunkt); in jeder ein Handel mit einem fremden
    Papier, außer an einem Feiertag. handel: [(Platz, ISIN, Preis, Zeitpunkt, Währung)]."""

    def __init__(self, uhr):
        self.uhr, self.handel, self.steht, self.feiertag, self.ohne_dateien, self.adressen = uhr, [], None, False, False, []

    def _name(self, kennung, t):
        return f"{kennung}-{dt.datetime.fromtimestamp(t, dt.UTC):%Y-%m-%dT%H_%M}.json.gz"

    def __call__(self, url):
        self.adressen.append(url)
        if "/download/" not in url:
            kennung = url.removeprefix(API)
            bis = min(self.uhr.t - 14 * 60, self.steht or self.uhr.t) // 60 * 60
            namen = [f"{kennung}-daily-2026-12-01.json.gz"] + [self._name(kennung, bis - 60 * i) for i in range(120)]
            if self.ohne_dateien:
                namen = [self._name(kennung, bis - 86400)]
            return io.BytesIO(json.dumps({"CurrentFiles": namen}).encode())
        datei = url.rsplit("/", 1)[1].removesuffix(".json.gz")
        kennung, minute = datei[:14], dt.datetime.strptime(datei[15:], "%Y-%m-%dT%H_%M").replace(tzinfo=dt.UTC).timestamp()
        zeilen = [] if self.feiertag else [(PLATZ[kennung], WEST, 7.5, minute + 1, "EUR")]
        zeilen += [h for h in self.handel if h[0] == PLATZ[kennung] and minute <= h[3] < minute + 60]
        return io.BytesIO(gzip.compress("".join(json.dumps(geschaeft(isin, preis, priceCurrency=waehrung, tradingDateAndTime=(
            f"{dt.datetime.fromtimestamp(t, dt.UTC):%Y-%m-%dT%H:%M:%S}.000000001Z"))) + "\n" for _, isin, preis, t, waehrung in zeilen).encode()))


@pytest.fixture
def echt(tag):  # noqa: F811
    t = lauf.Tageskurse(tag.m, Boerse(tag.uhr_test), quelle=quelle, schlafen=lambda s: None)
    zustimmung.setzen(tag.m.app.state.konten, quelle, None, tag.uhr_test.t)
    t.boerse, t.uhr_test, t.konto, t.dcon = t._netz, tag.uhr_test, tag.konto, tag.dcon
    return t


def laeufe(t, bis):
    """Alle zehn Minuten ein Lauf bis zu diesem Zeitpunkt; gibt die Zahl der Anfragen."""
    vorher = len(t.boerse.adressen)
    while t.uhr_test.t < bis:
        t.lauf()
        t.uhr_test.t += 600
    return len(t.boerse.adressen) - vorher


def test_von_der_datei_bis_zur_meldung(echt):
    uhr, b = echt.uhr_test, echt.boerse
    b.handel = [("Tradegate", NORD, 104.0, um(_tag(0), "11:50:10"), "EUR"), ("Tradegate", NORD, 106.0, um(_tag(0), "12:10:20"), "EUR"),
                ("Tradegate", NORD, 124.0, um(_tag(0), "12:10:40"), "USD")]
    laeufe(echt, um(_tag(0), "12:40"))
    assert len(_ausgang(echt.konto)) == 1 and zeile(echt.konto, "kurs_tag", NORD)["preis"] == 106.0
    uhr.t += 600
    assert echt.m.senden_lauf() == "ok" and echt.m.bote.aufrufe == 1
    assert "Erfundene ZZ00NORD0001 über deiner Marke 105,00 €: Kurs 106,00 € um 12:10 am 16.12.2026 (Tradegate, 15 Minuten verzögert)." in echt.m.bote.gesendet[0][2]
    dateien = [u for u in b.adressen if "/download/" in u]
    assert dateien and len(dateien) == len(set(dateien)) and not any("daily" in u for u in dateien)


@pytest.mark.parametrize("erster", ["07:46", "08:35"])
def test_eine_dateiliste_die_stehen_bleibt_ist_kein_feiertag(echt, erster):
    uhr, b, morgen = echt.uhr_test, echt.boerse, _tag(1)
    uhr.t, b.steht, b.feiertag = um(morgen, erster), um(morgen, "07:25"), True      # vor Beginn wird noch nichts gehandelt
    laeufe(echt, um(morgen, "09:00"))
    assert echt.stand()["ruht"] == {}
    b.steht, b.feiertag = None, False
    b.handel = [("Tradegate", NORD, 106.0, um(morgen, "08:50"), "EUR")]
    laeufe(echt, um(morgen, "09:20"))
    assert zeile(echt.konto, "kurs_tag", NORD)["preis"] == 106.0


def test_feiertag_schliesst_den_platz_und_der_status_nennt_ihn(echt):
    uhr, b, morgen = echt.uhr_test, echt.boerse, _tag(1)
    uhr.t, b.feiertag = um(morgen, "07:46"), True
    laeufe(echt, um(morgen, "10:30"))
    assert echt.stand()["grund"] == "feiertag" and echt.stand()["ruht"] == {"Tradegate": "feiertag"}
    assert laeufe(echt, um(morgen, "21:00")) == 0


def test_feiertag_ganz_ohne_dateien_kostet_hoechstens_die_listen(echt):
    uhr, b, morgen = echt.uhr_test, echt.boerse, _tag(1)
    uhr.t, b.ohne_dateien = um(morgen, "10:00"), True
    assert laeufe(echt, um(morgen, "12:00")) == 12 * 3 and not any("/download/" in u for u in b.adressen)
