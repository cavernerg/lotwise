"""Die Frage „Tag der Wahldividende prüfen“ ist keine Meldung einer Kapitalmaßnahme: ein neues Papier im Bankbericht danach
bleibt ein Eingang (U3), keine Abspaltung (U2)."""
import json

from lotwise.abgleich import bank
from tests.test_abgleich_bank import bericht, con, offen  # noqa: F401  (Fixture)


def test_tag_pruefen_macht_kein_neues_papier_zur_abspaltung(con):
    con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, buchung_id, papier_id, text, daten)
                   VALUES ('kapitalmassnahme', 'tag_pruefen', 'kapitalmassnahme:tag_pruefen:1', 1, 1, 'Tag prüfen', ?)""",
                (json.dumps({"datum": "2026-09-01", "anschaffung": "2026-08-20", "quelle": "x"}),))
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 10, 1), ("ZZ00BBBB0002", 5, 2))
    bank.nachbewerten(con)
    (d,) = [d for a, p, d in offen(con) if p == 2]
    assert d["ursache"] == "U3"
