"""Am Handy (390 und 320 px) ist kein Text abgeschnitten: auf jeder Seite, in jeder Frage, jedem Fenster, jeder Rückfrage und jedem
Sammelfenster. Ein neues Muster in fragen_muster.py, fenster.py, seiten.py oder test_sammelfenster.py wird von selbst mitgeprüft."""
import pytest

from tests import fragen_muster as M
from tests.oberflaeche import fenster as F
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.seiten import FENSTER, SEITEN
from tests.oberflaeche.sichtbar import abgeschnitten
from tests.oberflaeche.test_fragen_aufbau import TEILE, muster  # noqa: F401
from tests.oberflaeche.test_sammelfenster import FENSTER as SAMMEL
from tests.oberflaeche.test_sammelfenster import _oeffnen

pytestmark = pytest.mark.frist(900)
AUF = "() => document.querySelectorAll('#seite details, dialog[open] details').forEach(d => { d.open = true; })"


def _zu_und_auf(s, name):
    """Wie es zuerst dasteht und mit allem aufgeklappt."""
    s.ruhig()
    aus = abgeschnitten(s.page)
    s.page.evaluate(AUF)
    s.ruhig()
    return [f"{name}: {t}" for t in dict.fromkeys([*aus, *abgeschnitten(s.page)])]


def test_die_pruefung_sieht_jede_art_abzuschneiden(seite):
    """Ein Rollbereich, ein abschneidender Kasten und der Bildschirmrand verdecken Text; ein umgebrochener Satz ist ganz da."""
    p = seite(390).oeffne("#/hilfe")
    p.evaluate("""() => { const s = document.querySelector('#seite'); s.replaceChildren();
      for (const [name, weite, rand] of [['rollt', '300px', 'auto'], ['schneidet', '300px', 'hidden'], ['schirm', 'auto', 'visible'], ['passt', '300px', 'auto']]) {
        const k = document.createElement('div'), t = document.createElement('p'); k.style.width = weite; k.style.overflowX = rand;
        t.textContent = name + ' ein langer Satz'.repeat(8); if (name !== 'passt') t.style.whiteSpace = 'nowrap'; k.append(t); s.append(k); } }""")
    gesehen = [t.split("„")[1].split(" ")[0] for t in abgeschnitten(p, (390,))]
    assert [n for n in ("rollt", "schneidet", "schirm", "passt") if n in gesehen] == ["rollt", "schneidet", "schirm"]


@pytest.mark.parametrize("name", list(SAMMEL))
def test_sammelfenster(seite, name):
    s = seite(390)
    _, dlg, *_ = _oeffnen(s, name)
    dlg.get_by_role("checkbox", name="Alle auswählen", exact=True).wait_for()
    assert (m := _zu_und_auf(s, name)) == [], "\n".join(["", *m])


@pytest.mark.parametrize("f", [*F.RUECKFRAGEN, *F.EINGABEN], ids=lambda f: f.kennung)
def test_fenster_und_rueckfragen(browser, tmp_path, f):
    with F.lage(f.lage, browser, tmp_path, 390) as s:
        f.oeffnen(s)
        s.page.locator("dialog[open]").first.wait_for()
        assert (m := _zu_und_auf(s, f.kennung)) == [], "\n".join(["", *m])


@pytest.mark.parametrize("teil", range(TEILE))
def test_fragen(browser, muster, teil):  # noqa: F811
    s, maengel = Seite(browser, muster[0], 390), []
    try:
        for name, pid in M.je_fall(muster[1], list(M.FAELLE)[teil::TEILE]):
            s.oeffne(f"#/belege?t=pruefen&p={pid}").locator("#pfall #einzelheiten").wait_for(state="attached")
            maengel += _zu_und_auf(s, name)
            s.page.goto("about:blank")
    finally:
        s.schliessen()
    assert maengel == [], "\n".join(["", *maengel])


def test_seiten(seite_konto):
    s, maengel = seite_konto(390), []
    for name, adresse in SEITEN.items():
        s.oeffne(adresse)
        maengel += _zu_und_auf(s, name)
    for name, oeffnen in FENSTER.items():
        p = s.oeffne("#/uebersicht" if name == "melden" else "#/umsaetze")
        p.evaluate("async () => { " + oeffnen + "; }")
        p.locator("dialog[open]").first.wait_for()
        maengel += _zu_und_auf(s, name)
    assert maengel == [], "\n".join(["", *maengel])
