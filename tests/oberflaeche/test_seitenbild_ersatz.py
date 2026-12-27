"""Lässt sich eine Belegseite nicht zeichnen, sagt es ein Satz an ihrer Stelle; die Konsole bleibt leer. Alles erfunden."""
import re

import pytest
from playwright.sync_api import expect

from lotwise.lesen import kind
from tests.oberflaeche.conftest import unterwegs


def test_ersatz_statt_bild(seite_konto, monkeypatch):
    rufe = []

    def kaputt(auftrag, daten, **kw):
        rufe.append(auftrag)
        raise kind.KindFehler("abbruch", 1)
    s = seite_konto()
    monkeypatch.setattr(kind, "im_kind", kaputt)
    p = s.oeffne("#/belege")
    ersatz = p.locator("#pfall .blatt-bild", has_text="Die Belegseite ließ sich nicht anzeigen.")
    expect(ersatz).to_have_count(2)                                         # die Musterfrage zeigt zwei Belege
    expect(ersatz.first).to_be_visible()
    expect(p.locator("#pfall .blatt-bild img")).to_have_count(0)
    assert rufe == ["seitenbild"] * 4                                       # je Bild einmal wiederholt
    expect(p.locator("#pfall").get_by_role("link", name=re.compile("Beleg ansehen")).first).to_be_visible()
    s.sauber()


def test_konsolenfehler_nennt_adresse_und_status(seite):
    s = seite()
    p = s.oeffne("#/belege")
    p.evaluate("fetch('/api/dokumente/999999').then(r => r.status)")
    unterwegs(p, s.fehler)                                                  # die Meldung des Browsers kommt nach der Antwort
    with pytest.raises(AssertionError, match=r"status of 404 .*\[/api/dokumente/999999\]"):
        s.sauber()


def test_hoechstens_zwei_bilder_zugleich_und_die_letzte_seite_gewinnt(seite_konto, monkeypatch):
    """Schnell geblättert oder viele Vorschauen geöffnet: Der Browser fragt nacheinander, statt vom Server eine Absage zu bekommen."""
    import threading
    import time
    from tests.muster import pdf
    png, sperre, stand = kind.im_kind("seitenbild", pdf.pdf(pdf.abrechnung(isin="ZZ00NORD0002")), seite=1, dpi=20), threading.Lock(), {"jetzt": 0, "hoechstens": 0, "rufe": 0}

    def langsam(auftrag, daten, **kw):
        with sperre:
            stand["jetzt"] += 1
            stand["rufe"] += 1
            stand["hoechstens"] = max(stand["hoechstens"], stand["jetzt"])
        time.sleep(0.2)
        with sperre:
            stand["jetzt"] -= 1
        return png
    s = seite_konto()
    p = s.oeffne("#/belege")
    bild = p.locator("#pfall .blatt-bild img[src]").first                    # ohne src steht es noch in der Schlange
    bild.wait_for()
    adresse = bild.get_attribute("src")
    monkeypatch.setattr(kind, "im_kind", langsam)
    ergebnis = p.evaluate("""async src => {
      const { seitenBild } = await import('/js/ui/beleg.js');
      const warte = b => new Promise(r => { b.addEventListener('load', () => r(b.src)); b.addEventListener('error', () => r('fehler')); });
      const bilder = Array.from({ length: 7 }, () => new Image()), alle = bilder.map(warte);
      bilder.forEach((b, i) => seitenBild(b, src + '?b=' + i));
      const eins = new Image(); let zuletzt = '';
      eins.addEventListener('load', () => { zuletzt = eins.src; });
      for (let i = 0; i < 9; i++) seitenBild(eins, src + '?s=' + i);
      const ende = Date.now() + 15000, fertig = await Promise.all(alle);
      while (!zuletzt.endsWith('?s=8') && Date.now() < ende) await new Promise(r => setTimeout(r, 20));
      return [...fertig, zuletzt].map(x => x.slice(-4));
    }""", adresse)
    assert ergebnis == [*(f"?b={i}" for i in range(7)), "?s=8"]
    assert stand["hoechstens"] <= 2 and stand["rufe"] <= 9
    s.sauber()


@pytest.mark.parametrize("breite, schema", [(1440, "light"), (390, "light"), (320, "light"), (390, "dark")])
def test_neu_lesen_sagt_wenn_gerade_kein_platz_ist(seite_konto, monkeypatch, breite, schema):
    """Die Oberfläche versucht es einmal selbst wieder; bleibt es dabei, sagt ein Satz, was los ist, und derselbe Knopf geht danach."""
    from lotwise.web import routen_dokumente as rd
    s = seite_konto(breite=breite, schema=schema)
    p = s.oeffne("#/belege?t=alle")
    monkeypatch.setattr(rd, "LESEN_GESAMT", 0)
    menue = p.locator("#seite tr").get_by_role("button", name=re.compile("^Neu lesen")).first
    menue.click()
    p.locator("#seite tr .bn-menue:visible").get_by_role("button", name="Noch einmal lesen").click()
    satz = p.get_by_text("Lotwise liest gerade zu viele Belege. Versuch es gleich noch einmal.")
    expect(satz.first).to_be_visible()
    s.foto("neu-lesen-kein-platz")
    s.sauber(erlaubt=["429"])                                               # solange sie dasteht: Sie bricht um und ragt nirgends hinaus
    zelle, band = p.locator("#seite tr", has=satz).bounding_box(), p.locator("#seite .am-knopf").bounding_box()
    assert zelle["x"] <= band["x"] and band["x"] + band["width"] <= zelle["x"] + zelle["width"] + 1 and 200 <= band["width"] and band["height"] < 90
    if breite < 760:
        assert band["width"] > breite * 0.7                                 # eigene Zeile: Sie drückt nichts daneben zusammen
    monkeypatch.setattr(rd, "LESEN_GESAMT", 6)
    menue.click()
    p.locator("#seite tr .bn-menue:visible").get_by_role("button", name="Noch einmal lesen").click()
    expect(p.get_by_text(re.compile("Neu gelesen")).first).to_be_visible()
    s.sauber(erlaubt=["429"])
