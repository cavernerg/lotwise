"""Der Ersatz für die Konten (ersatz.py) antwortet auch dann, wenn eine Anfrage am Abfangen im Browser vorbeikommt: Der Browser meldet
manche Anfrage ohne Netzkennung, und der Treiber schickt sie dann ungefragt an den Musterserver. Der kennt im Entwicklungsmodus kein Konto."""
import pytest
from playwright.sync_api import expect


@pytest.mark.parametrize("adresse, zu_sehen", [("#/konten", "lena"), ("#/konto", "erika")])
def test_antwort_kommt_auch_am_abfangen_vorbei(seite, adresse, zu_sehen):
    s = seite(1440)
    s.page.unroute_all()                                   # jede Anfrage geht jetzt an den Musterserver
    p = s.oeffne(adresse)
    expect(p.locator("#seite")).to_contain_text(zu_sehen)
    s.sauber()


def test_eine_eigene_antwort_des_tests_geht_vor(seite):
    s = seite(1440)
    s.page.route("**/api/konten", lambda r: r.fulfill(json={"konten": [{**s.ersatz.konto, "name": "berta"}], "anzahl": 1, "lokal_aus": False}))
    expect(s.oeffne("#/konten").locator("#seite")).to_contain_text("berta")
    s.sauber()
