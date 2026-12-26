"""Rechenweise: Vorgabe ist „nach Steuern“; der Filter auf Papiere und ein Satz mit Knopf auf der Papierseite stellen „vor Steuern“ oder „nach Steuern“ ein.
Der Wechsel steht in der Adresse, überlebt das Neuladen, zählt nicht als Filter und fehlt auf der Übersicht. Nur Musterdaten."""
import re

from playwright.sync_api import expect

NACH, VOR = "nach Steuern", "vor Steuern"


def gerechnet(p, name=NACH):
    """Die Papierseite sagt, wie sie rechnet."""
    if name == NACH:                                                        # die Vorgabe steht nicht da, nur der Knopf zur anderen Rechenweise
        expect(umschalter(p, VOR)).to_be_visible()
        expect(p.locator("#standHeute")).not_to_contain_text("Gerechnet")
        return
    expect(p.locator("#standHeute")).to_contain_text(f"Gerechnet {name}.")


def umschalter(p, name):
    return p.get_by_role("button", name=f"{name[0].upper()}{name[1:]} zeigen")


def waehle_im_filter(p, name):
    """Auf „Papiere“ steht die Wahl im Filter."""
    p.locator("#filterBtn").click()
    p.locator("#formular[open]").get_by_label(name).check()
    p.locator("#formular[open] button.haupt").click()


def steht_da(p, name):
    """Die Unterzeile von „Papiere“ nennt die Rechenweise nur, wenn sie von der Vorgabe abweicht."""
    unter = p.locator(".seitenkopf .unter")
    expect(unter).to_contain_text("im Bestand")
    (expect(unter).not_to_contain_text if name == NACH else expect(unter).to_contain_text)(VOR)


def tabelle(p):
    return p.locator("#seite table").first.inner_text()


def test_ohne_angabe_ist_nach_steuern_und_filter_wechselt(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    steht_da(p, NACH)
    expect(p.get_by_role("group", name="Rechenweise")).to_have_count(0)     # steht im Filter, nicht mehr über der Liste
    expect(p.locator(".chip button")).to_have_count(0)                      # die Vorgabe ist kein aktiver Filter
    expect(p.get_by_role("button", name="Filter zurücksetzen")).to_have_count(0)
    nach = tabelle(p)

    waehle_im_filter(p, VOR)
    expect(p).to_have_url(re.compile(r"steuer=0"))
    steht_da(p, VOR)
    expect(p.locator(".chip")).to_have_count(0)                             # eine Ansicht, kein Filter
    assert tabelle(p) != nach                                              # die Zahlen ändern sich

    p = s.oeffne("#/kaeufe?g=kauf&steuer=0")                               # Neuladen: Wahl bleibt
    steht_da(p, VOR)
    waehle_im_filter(p, NACH)
    expect(p).not_to_have_url(re.compile(r"steuer="))                      # Vorgabe steht nicht in der Adresse
    steht_da(p, NACH)
    assert tabelle(p) == nach
    s.sauber()


def test_wahl_per_tastatur(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    p.locator("#filterBtn").focus()
    p.keyboard.press("Enter")
    p.locator("#formular[open]").get_by_label(NACH).focus()
    p.keyboard.press("ArrowUp")
    p.keyboard.press("Enter")
    steht_da(p, VOR)
    p.locator("#filterBtn").focus()                                         # zurück auf demselben Weg
    p.keyboard.press("Enter")
    p.locator("#formular[open]").get_by_label(VOR).focus()
    p.keyboard.press("ArrowDown")
    p.keyboard.press("Enter")
    steht_da(p, NACH)
    p = s.oeffne("#/papier/ZZ00POLA0004")                                   # auf der Seite des Papiers ein Satz mit Knopf
    umschalter(p, VOR).focus()
    p.keyboard.press("Enter")
    gerechnet(p, VOR)
    expect(umschalter(p, NACH)).to_be_focused()
    p.keyboard.press("Space")
    gerechnet(p)


def test_chip_auf_papierseite_und_kaufseite(seite):
    s = seite()
    p = s.oeffne("#/papier/ZZ00POLA0004")
    gerechnet(p)
    umschalter(p, VOR).click()
    expect(p).to_have_url(re.compile(r"steuer=0"))
    gerechnet(p, VOR)
    p = s.oeffne("#/kaeufe?k=3")
    kauf = p.locator("#kaufAuszug .re")
    expect(kauf).to_contain_text(NACH)
    umschalter(p, VOR).click()
    expect(p).to_have_url(re.compile(r"steuer=0"))
    expect(kauf).to_contain_text(VOR)                                       # der offene Kauf rechnet mit
    expect(kauf).not_to_contain_text(NACH)


def test_uebersicht_ohne_chip_und_hinweis_nur_bei_abweichung(seite):
    s = seite()
    p = s.oeffne("#/uebersicht")
    expect(p.get_by_role("group", name="Rechenweise")).to_have_count(0)
    expect(p.locator("#immerEcht", has_text="rechnet immer nach Steuern")).to_have_count(0)
    p = s.oeffne("#/uebersicht?steuer=0")
    expect(p.get_by_role("group", name="Rechenweise")).to_have_count(0)
    expect(p.locator("#immerEcht", has_text="rechnet immer nach Steuern")).to_have_count(1)


def test_filter_zuruecksetzen_nimmt_jedes_schildchen_weg_und_laesst_die_rechenweise(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?steuer=0&div=0&q=a")
    steht_da(p, VOR)
    p.get_by_role("button", name="Filter zurücksetzen").click()
    expect(p).not_to_have_url(re.compile(r"div=|q="))
    expect(p.locator(".chip")).to_have_count(0)
    steht_da(p, VOR)


def test_chip_bleibt_mit_verborgenen_betraegen(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    p.get_by_role("button", name=re.compile("verbergen", re.I)).first.click()
    steht_da(p, NACH)
