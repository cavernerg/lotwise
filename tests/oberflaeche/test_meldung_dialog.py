"""Eine Meldung, die aus einem offenen Fenster heraus kommt, bleibt sichtbar, wenn das Fenster danach schließt."""
from playwright.sync_api import expect


def test_meldung_bleibt_sichtbar_wenn_das_fenster_schliesst(seite):
    s = seite()
    p = s.oeffne("#/belege")
    # Reihenfolge wie beim Speichern aus der Prüfliste: Fenster offen, Meldung, dann schließt das Fenster; kein Seitenaufbau danach
    p.evaluate("""import('/js/ui/meldung.js').then(m => {
        const d = document.getElementById('formular');
        d.showModal(); m.toast('Erledigt'); d.close('ok');
    })""")
    expect(p.locator("#toast", has_text="Erledigt")).to_be_visible()
    assert p.evaluate("document.getElementById('toast').parentElement === document.body")
