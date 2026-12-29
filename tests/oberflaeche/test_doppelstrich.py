"""Der Doppelstrich unter dem Depotwert: Er steht nur, wenn zu jeder Zahl ein Beleg vorliegt, die Kontoauszüge lückenlos sind und die
Bank dieselben Stückzahlen nennt. Ein kleines erfundenes Konto, eingelesen aus PDFs, von Hand nachgerechnet:

    1.000,00 € eingezahlt; 10 Lindenhof zu 20,00 € und 9,90 € Gebühren = 209,90 €; 20 Kranich zu 12,00 € und 9,90 € = 249,90 €;
    5,00 € Dividende auf Lindenhof. Auf dem Konto bleiben 1.000,00 − 209,90 − 249,90 + 5,00 = 545,20 €.
    Kurse heute 23,00 € und 11,00 €: 10 × 23,00 + 20 × 11,00 = 450,00 €. Zusammen 995,20 €.
    Gewinn: 450,00 − 209,90 − 249,90 + 5,00 = −4,80 €; 1.000,00 − 4,80 = 995,20 €."""
import datetime as dt
import re
import sqlite3

import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise import db
from lotwise.einlesen import depots
from tests.muster import pdf as M
from tests.muster.depot import papier
from tests.muster.kontobewegungen import MONATE
from tests.oberflaeche.belege_muster import datei
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_ablaeufe import hochladen
from tests.oberflaeche.zwei_depots import KRAN, LIND

pytestmark = pytest.mark.frist(600)
HEUTE = dt.date.today()
KONTO = "9999999 01"
MONATSENDE = HEUTE.replace(day=1) - dt.timedelta(1)          # so weit reicht der letzte Auszug im Alltag
VON, KAUF1, KAUF2, DIV, BIS = (HEUTE - dt.timedelta(t) for t in (60, 50, 45, 20, 0))


def _t(d):
    return f"{d:%d.%m.%Y}"


def _lang(d):
    return f"{d.day}. {MONATE[d.month - 1]} {d.year}"


def _kauf(p, stueck, kurs, kurswert, belastung, tag, beleg):
    return M.pdf(M.abrechnung(name=(p[2],), wkn=p[1], isin=p[0], stueck=stueck, kurs=kurs, schluss=f"{_t(tag)} / 10:00", geld=(("Kurswert", "EUR", kurswert), ("Provision", "EUR", "9,90")),
                              ende=(("Belastung", "EUR", belastung),), datum=_lang(tag), valuta=_t(tag), beleg=beleg, konto=KONTO, depot=KONTO))


def _dividende(tag=None, p=LIND, stueck="10", betrag="5,00"):
    DIV = tag or globals()["DIV"]
    return M.pdf(M.ertrag(stueck=f"{stueck},000000", wkn=p[1], isin=p[0], name=(p[2],), je=("Dividende pro Stück", f"{float(betrag.replace(',', '.')) / int(stueck):.10f}".replace(".", ",") + " EUR"),
                          rechts=(("Zahlbar", _t(DIV)), ("Ex-Tag", _t(DIV - dt.timedelta(3))), ("Geschäftsjahr", str(DIV.year))), ursprungsland="Deutschland",
                          geld=(("Bruttoertrag", f"{betrag} EUR"),), umrechnung=None, wert=("Gutschrift mit Wert", _t(DIV), f"{betrag} EUR"), steuer=(),
                          konto_satz=f"Wir überweisen den Betrag von {betrag} EUR auf Ihr Konto {KONTO}.", datum=_lang(DIV), depot=f"999 {KONTO}"))


def _auszug(bis=BIS):
    def kauf(p, stueck, betrag, tag, beleg):
        return (_t(tag), _t(tag), betrag, ["WERTPAPIER-KAUF            FIL/DEPOT-NR:", f"999/{KONTO}          STK/NOM:          {stueck}", p[2], f"WKN{p[1]}ISIN:{p[0]}             BELEGNR.", beleg])
    zeilen = [(_t(VON), _t(VON), "+ 1.000,00", ["Erika Mustermann", "IBAN DE00 9999 9999 0999 9999 99", "Sparen"], "SEPA Gutschrift von"),
              kauf(LIND, 10, "- 209,90", KAUF1, "7100000002"), kauf(KRAN, 20, "- 249,90", KAUF2, "7100000001"),
              (_t(DIV), _t(DIV), "+ 5,00", ["ZINSEN/DIVIDENDEN/ERTRAEGE STK/NOM:         10", LIND[2], f"WKN{LIND[1]}ISIN:{LIND[0]}", "00000000000      IHRE REF: DEP 999/999999901"])]
    if DIV > bis:                                    # dann belegt sie erst der nächste Auszug
        zeilen.pop()
    return M.pdf(M.kontoauszug(zeilen, konto=KONTO, von=_t(VON), bis=_t(bis), alt=(_t(VON - dt.timedelta(1)), "+ 0,00"), neu="+ 540,20" if DIV > bis else "+ 545,20", datum=_lang(bis), auszug="1"))


def _depotauszug(kranich="20"):
    pos = [M.position(stueck=s, name=(p[2],), wkn=p[1], isin=p[0], waehrung="EUR", kurs=k, marktwert=w, anteil="1,00", datum=_t(BIS))
           for p, s, k, w in ((LIND, "10", "23,00000", "230,00"), (KRAN, kranich, "11,00000", "220,00"))]
    return M.pdf(M.bestand(pos, stichtag=_t(BIS), depot=KONTO))


@pytest.fixture
def konto(browser, tmp_path):
    """konto(breite, *belege) → Seite eines Kontos, das nur aus diesen Belegen besteht."""
    env, offen = ms.umgebung(tmp_path, muster=False, entwicklung=True), []
    con = db.oeffnen(ms.datenbank(env))
    for p, name, kurse in ((LIND, "Lindenhof Immobilien AG", (20.0, 23.0)), (KRAN, "Kranich Logistik AG", (12.0, 11.0))):
        pid = papier(con, p[0], name, wkn=p[1], kursquelle="yahoo", symbol=p[1] + ".DE")
        tag = VON - dt.timedelta(5)
        while tag <= HEUTE:
            if tag.weekday() < 5:
                con.execute("INSERT INTO kurs(papier_id, datum, kurs, waehrung, quelle, status) VALUES (?,?,?,'EUR','yahoo','ok')", (pid, tag.isoformat(), kurse[tag > KAUF2 + dt.timedelta(5)]))
            tag += dt.timedelta(1)
    con.commit()
    depots.konto_zuordnen(con, KONTO, "eigen")
    con.close()
    with ms.laufender_server(env) as basis:
        def oeffnen(breite, *belege):
            s = Seite(browser, basis, breite)
            offen.append(s)
            s.env = env
            if belege:
                hochladen(s, *[datei(n, b) for n, b in belege])
                s.ruhig(timeout=120000)
            return s
        yield oeffnen
        for s in offen:
            s.schliessen()


def _kranich():
    return ("Kauf Kranich.pdf", _kauf(KRAN, "20", "12,00", "240,00", "249,90", KAUF2, "7100000001 / 000001"))


def _alle(depotauszug=None, mit_konto=True, mit_kranich=True, bis=BIS):
    return [_kranich()] * mit_kranich + [("Kauf Lindenhof.pdf", _kauf(LIND, "10", "20,00", "200,00", "209,90", KAUF1, "7100000002 / 000002")),
            ("Dividende Lindenhof.pdf", _dividende()), ("Depotauszug.pdf", depotauszug or _depotauszug())] + [("Kontoauszug 1.pdf", _auszug(bis))] * mit_konto


def _bestaetigen(s):
    """Die Einzahlung hat Lotwise nur vorgeschlagen; der Nutzer bestätigt sie."""
    con = sqlite3.connect(ms.datenbank(s.env))
    ids = [i for (i,) in con.execute("SELECT id FROM kontobewegung WHERE betrag_kw = 100000")]
    con.close()
    assert len(ids) == 1
    r = _senden(s, "post", "/api/bewegungen/bestaetigen", {"ids": ids})
    assert r.ok, r.text()


def _senden(s, weg, pfad, daten=None):
    return getattr(s.page.request, weg)(s.basis + pfad, headers={"Origin": s.basis}, **({"data": daten} if daten is not None else {}))


def _neu(s):
    p = s.oeffne("#/uebersicht")
    p.reload()
    s.ruhig()
    return p


def _wert(p, art, betrag, satz):
    """Die große Zahl und die Summe der Rechnung tragen denselben Strich. Was fehlt, steht daneben; was der Doppelstrich heißt, erklärt
    nur die Blase an der Zahl (Maus, Fokus, Finger, Vorleseprogramm)."""
    klappe = p.locator("#h-rechnung .k-knopf")                                        # am Handy ist die Rechnung anfangs zu
    if klappe.count() and klappe.get_attribute("aria-expanded") == "false":
        klappe.click()
    gross = p.locator("#depotwert .r").first
    expect(gross).to_contain_text(betrag)
    for x in (gross, p.locator("#rechnung tr.su .r").first):
        klassen = x.get_attribute("class").split()
        assert ("belegt" in klassen, "offen" in klassen) == (art == "belegt", art == "offen"), (klassen, art)
        if art == "belegt":
            assert satz in x.evaluate("e => e.getAttribute('aria-describedby').split(' ').map(i => document.getElementById(i).textContent).join(' ')")
            _erklaert(p, x, satz)
    if art != "belegt":
        expect(p.locator(".re-satz").first).to_contain_text(satz)
        return
    expect(p.locator(".re-satz, .ub-satz, #kontoHinweis")).to_have_count(0)
    expect(p.locator("#seite")).not_to_contain_text(re.compile("[Bb]elegt|Doppelstrich"), use_inner_text=True)


def _erklaert(p, x, satz):
    blase = p.locator("#erkl-blase")
    for auf in (x.hover, x.focus, x.tap if p.viewport_size["width"] < 500 else x.click):
        auf()
        expect(blase).to_be_visible()                                            # verborgen trägt sie noch den Satz vom vorigen Wort
        expect(blase).to_have_text(satz)
        p.keyboard.press("Escape")
        expect(blase).to_be_hidden()
        p.evaluate("document.activeElement.blur()")
        p.mouse.move(2, 2)


def _keine_frage(s):
    assert [(p["art"], p["unterart"], p["text"]) for p in s.ersatz.echt("/api/pruefliste")["pruefpunkte"]] == []


@pytest.mark.parametrize("breite", [1440, 390])
def test_alles_belegt_dann_fehlt_ein_beleg(konto, breite):
    s = konto(breite)
    # den Kauf Kranich zuerst von Hand, ohne Beleg
    r = _senden(s, "post", "/api/buchungen", {"buchung": {"depot": "eigen", "art": "kauf", "isin": KRAN[0], "datum": KAUF2.isoformat(), "stueck": 20, "netto": 249.9, "gebuehren": 9.9, "kurs": 12.0, "kurs_waehrung": "EUR"}})
    assert r.ok, r.text()
    hochladen(s, *[datei(n, b) for n, b in _alle(mit_kranich=False)])
    s.ruhig(timeout=120000)
    _bestaetigen(s)
    _wert(_neu(s), "offen", "995,20", "Zu einem Kauf fehlt der Beleg")
    # der Beleg kommt dazu: alles ist belegt
    hochladen(s, datei(*_kranich()))
    s.ruhig(timeout=120000)
    _keine_frage(s)
    p = _neu(s)
    _wert(p, "belegt", "995,20", "Alles belegt.")
    s.foto(f"doppelstrich-{breite}")
    # und einer wieder weg: der Depotauszug, vom Kauf gelöst und gelöscht. Die Zahl bleibt, das Versprechen nicht
    con = sqlite3.connect(ms.datenbank(s.env))
    (dok,), = con.execute("SELECT id FROM dokument WHERE dateiname = 'Depotauszug.pdf'").fetchall()
    kaeufe = con.execute("SELECT DISTINCT buchung_id FROM beleg_bezug WHERE dokument_id = ?", (dok,)).fetchall()
    con.close()
    for pfad in [f"/api/buchungen/{b}/belege/{dok}" for (b,) in kaeufe] + [f"/api/dokumente/{dok}"]:
        r = _senden(s, "delete", pfad)
        assert r.ok, r.text()
    _wert(_neu(s), "offen", "995,20", "Dein Bestand ist noch nicht mit jedem Depotauszug verglichen")
    s.foto(f"doppelstrich-beleg-fehlt-{breite}")


@pytest.mark.parametrize("breite", [1440, 390])
def test_auszug_bis_monatsende(konto, breite):
    """Der letzte Auszug endet am Monatsende, die Kurse sind neuer: Der Doppelstrich gilt, solange auch danach alles seinen Beleg hat.
    Ohne Auszug bis heute zählt nur das Depot: 450,00 €."""
    satz = f"Belegt bis zum {_t(MONATSENDE)}. Neuere Kontobewegungen kennt Lotwise erst mit dem nächsten Kontoauszug."
    s = konto(breite, *_alle(bis=MONATSENDE))
    _bestaetigen(s)
    p = _neu(s)
    _wert(p, "belegt", "450,00", satz)
    p.locator("#depotwert .r").first.focus()
    expect(p.locator("#erkl-blase")).to_have_text(satz)
    s.foto(f"doppelstrich-erklaerung-{breite}", ganz=False)
    p.keyboard.press("Escape")
    frei = """() => [...document.querySelectorAll('.ub-titel .wort')].every(w => { const r = w.getBoundingClientRect(); return w.contains(document.elementFromPoint(r.x + r.width / 2, r.bottom - 2)); })"""
    assert p.evaluate(frei)                          # die Tippfläche der Zahl verdeckt die Wörter darüber nicht
    # eine Zahlung nach dem Auszug, von Hand und ohne Beleg
    r = _senden(s, "post", "/api/buchungen", {"buchung": {"depot": "eigen", "art": "dividende", "isin": KRAN[0], "datum": HEUTE.isoformat(), "stueck": 20, "brutto": 4.0, "netto": 4.0}})
    assert r.ok, r.text()
    _wert(_neu(s), "offen", "450,00", "Zu einer Zahlung fehlt der Beleg")
    # ihr Beleg kommt dazu
    hochladen(s, datei("Dividende Kranich.pdf", _dividende(HEUTE, KRAN, "20", "4,00")))
    s.ruhig(timeout=120000)
    _keine_frage(s)
    _wert(_neu(s), "belegt", "450,00", satz)


def test_zahlung_noch_nicht_bestaetigt(konto):
    """Alle Auszüge sind da; der Satz darf nicht behaupten, es fehle einer."""
    s = konto(1440, *_alle())
    p = _neu(s)
    _wert(p, "offen", "995,20", "Eine Zahlung auf dem Bankkonto ist noch nicht bestätigt")
    expect(p.locator(".re-satz").first).not_to_contain_text("fehlen")
    _bestaetigen(s)
    _wert(_neu(s), "belegt", "995,20", "Alles belegt.")


def test_bank_nennt_andere_stueckzahl(konto):
    s = konto(1440, *_alle(_depotauszug("19")))
    _bestaetigen(s)
    p = _neu(s)
    klassen = p.locator("#depotwert .r").first.get_attribute("class").split()
    assert "offen" in klassen and "belegt" not in klassen
    expect(p.locator(".re-satz").first).to_contain_text("Eine Frage ist offen.")


def test_ohne_kontoauszug(konto):
    """Ohne Auszug zählt nur das Depot: 10 × 23,00 + 20 × 11,00 = 450,00 €."""
    s = konto(1440, *_alle(mit_konto=False))
    _wert(_neu(s), "offen", "450,00", "Es fehlen Kontoauszüge")
