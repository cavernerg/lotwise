"""Ganzer Ordner mit Unterordnern: 1.850 erfundene Mini-PDFs in 34 verschachtelten Ordnern über „Ordner auswählen“; nur PDFs
gehen an den Server (versteckte und andere Dateien werden gezählt), eine nicht lesbare Datei wird übersprungen und mit
Unterordner genannt, gleiche Namen in verschiedenen Ordnern stören sich nicht; Pakete wie immer, die Seite bleibt bedienbar.
Die Antwort des Servers ist nachgestellt (Tempo), die Unterordner gehen nie an den Server."""
import json
import re

import pytest
from playwright.sync_api import expect

ANZAHL, ORDNER = 1850, 34
MINI = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def _baum(wurzel):
    pdfs = 0
    for o in range(ORDNER):
        d = wurzel / "Bank" / f"{2000 + o // 10}" / f"Mappe {o:02d}"
        d.mkdir(parents=True, exist_ok=True)
        n = ANZAHL // ORDNER + (1 if o < ANZAHL % ORDNER else 0)
        for i in range(n):
            (d / f"Beleg {i:03d}.pdf").write_bytes(MINI + f"{o}-{i}".encode())   # gleiche Namen in jedem Ordner
            pdfs += 1
        if o % 10 == 0:
            (d / "desktop.ini").write_text("x"); (d / "Thumbs.db").write_bytes(b"x"); (d / "Notiz.txt").write_text("x")
    (wurzel / "Bank" / "2000" / "Mappe 00" / "platzhalter.pdf").write_bytes(MINI)     # wird im Browser unlesbar gemacht
    assert pdfs == ANZAHL
    return wurzel / "Bank", 3 * -(-ORDNER // 10)                                                     # jeder zehnte Ordner mit drei anderen Dateien


@pytest.mark.frist(1200)
def test_ordner_mit_unterordnern_hochladen(seite, tmp_path):
    wurzel, andere = _baum(tmp_path)
    s = seite()
    p = s.page
    # eine Datei wie ein nicht heruntergeladener Cloud-Platzhalter: Lesen schlägt fehl
    p.add_init_script("""const alt = File.prototype.arrayBuffer;
      File.prototype.arrayBuffer = function () { return this.name === 'platzhalter.pdf' ? Promise.reject(new DOMException('nicht lesbar', 'NotReadableError')) : alt.call(this); };""")
    gesendet, namen = [], []
    def server(route):
        teile = re.findall(rb'filename="([^"]*)"', route.request.post_data_buffer)
        gesendet.append(len(teile))
        namen.extend(t.decode() for t in teile)
        dateien = [{"datei": t.decode(), "ergebnis": "ohne_buchungsinhalt", "dokument_id": 10000 + len(namen) + i} for i, t in enumerate(teile)]
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"dateien": dateien, "summen": {"ohne_buchungsinhalt": len(teile)}, "datenstand": 1}))
    p.route(re.compile(r".*/api/dokumente$"), lambda r: server(r) if r.request.method == "POST" else r.continue_())
    s.oeffne("#/belege")
    expect(p.locator(".fr-kopf button, .ablage button").last).to_have_text("Ganzen Ordner auswählen")
    p.set_input_files("#ordner", str(wurzel))
    expect(p.locator("#lauf")).to_contain_text(f"{ANZAHL + 1:,} PDFs".replace(",", "."))   # Anzahl und Größe (der Platzhalter zählt noch mit)
    p.locator("#nav a").filter(has_text="Papiere").first.click()                         # Seite bleibt bedienbar
    expect(p.locator("table.t").first).to_be_visible()
    p.locator("#nav a").filter(has_text="Belege").first.click()
    expect(p.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=900000)
    s.ruhig(timeout=120000)
    assert sum(gesendet) == ANZAHL and max(gesendet) <= 25                          # nur PDFs, in Paketen; der Platzhalter nicht
    assert all("/" not in n and "\\\\" not in n for n in namen)                     # Unterordner gehen nicht an den Server
    lauf = p.locator("#lauf")
    expect(lauf).to_contain_text(f"{andere} Dateien im Ordner sind keine Belege und wurden nicht hochgeladen.")
    expect(lauf.locator(".lauf-summen")).to_contain_text("1 nicht gelesen")
    expect(lauf.locator(".selbst")).to_contain_text("2000/Mappe 00/platzhalter.pdf")   # sofort sichtbar, mit Unterordner
    assert any("/Beleg" in z for z in s.einzelheiten())                                # Ergebnis zeigt den Unterordner
    s.foto("ordner-upload", ganz=False)
    s.sauber()
