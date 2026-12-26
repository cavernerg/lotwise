"""Das Musterdepot (auch das Beispielkonto des Musterservers) liefert die Angaben zur Rechenprobe wie ein eingelesenes Konto."""
from lotwise.ausgabe import depot_json
from tests.muster import depot as muster


def test_belegte_buchungen_haben_eine_aufgegangene_probe():
    teile = [x for t in depot_json.daten(muster.bauen(), "test", "2026-12-16")["tranchen"] for x in (t, *t["abgaenge"], *t["ertraege"])]
    belegt = [x for x in teile if not x["ohne_beleg"]]
    assert len(belegt) > 20
    assert [(x["buchung_id"], x["probe"]) for x in belegt if x["probe"] != "ok"] == []
    assert {x["probe"] for x in teile if x["ohne_beleg"]} <= {None}
