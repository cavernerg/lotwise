"""Probe der Meldungen an einer Kopie eines Kontos (tools/meldungen_probe.py): trocken, ohne Netz und ohne Schlüsseldatei;
die Ausgabe nennt nur Anzahlen je Regelart, Zustand und Sendungszustand. Musterdepot, erfunden."""
import io
import re

import muster_server as ms
import meldungen_probe


def test_probe_trocken_nur_anzahlen(tmp_path):
    env = ms.umgebung(tmp_path, muster=True)
    aus = io.StringIO()
    erg = meldungen_probe.probe(env["LOTWISE_PFAD"], "muster", tage=2, ausgabe=aus, start=1797400800.0)
    text = aus.getvalue()
    assert set(erg["sendungen"]) <= {"trocken"}
    assert {art for art, _ in erg["regeln"]} >= {"beleg_gebucht", "pruefpunkt_neu", "abgleich", "kurse_veraltet", "kurs_marke", "ertrag_eingang", "kauf_jahrestag"}
    assert text.startswith("regeln:") and "anlaesse:" in text and "sendungen:" in text
    assert not re.search(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b", text)          # keine ISIN
    for zeile in text.splitlines():
        assert zeile.endswith(":") or re.fullmatch(r"  [a-z_]+( / [a-z_]+)?: \d+", zeile), zeile
    assert not (tmp_path / "geheim").exists()                         # kein Schlüssel angelegt
