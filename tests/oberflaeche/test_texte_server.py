"""Texte der Oberfläche passen zu dem, was der Server liefert (ohne Browser)."""
import re
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[2]
TEXTE = (WURZEL / "oberflaeche/js/texte.js").read_text(encoding="utf-8")


def _schluessel(objekt):
    m = re.search(r"^\s*" + objekt + r": \{(.*?)\},?\s*$", TEXTE, re.M)
    assert m, objekt
    return set(re.findall(r"(\w+):", m.group(1)))


def test_ursachen_des_abgleichs_wie_im_server():
    bank = (WURZEL / "lotwise/abgleich/bank.py").read_text(encoding="utf-8")
    vom_server = set(re.findall(r'return "(U\d)"', bank)) | {"recht"}
    assert vom_server <= _schluessel("ursache")
    ui = dict(re.findall(r"(U\d): '([^']*)'", re.search(r"ursache: \{(.*?)\}", TEXTE).group(1)))
    assert "Split" in ui["U1"] and "Abspaltung" in ui["U2"] and "Zugang" in ui["U3"] and "Abgang" in ui["U5"]


def _feldnamen_des_servers():
    """Alle Feldnamen, die der Server in Feldfehlern ({feld: grund}) nennen kann: Buchungs- und Papierfelder, dazu jeder feste
    Schlüssel in Regelverstoss(…, {…}), fehler["…"] = … und den Prüfern _objekt/_bid."""
    import ast

    from lotwise.einlesen.antworten import PAPIERFELDER
    from lotwise.kern.regeln import FELDER
    namen = set(FELDER) | set(PAPIERFELDER) | {"buchung_id"}
    for datei in (WURZEL / "lotwise").rglob("*.py"):
        if (WURZEL / "lotwise" / "ki") in datei.parents:
            continue                                                # Eingaben der Werkzeuge: sieht nur das KI-Programm, nie die Oberfläche
        for n in ast.walk(ast.parse(datei.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call):
                f = getattr(n.func, "id", getattr(n.func, "attr", ""))
                if f == "Regelverstoss":
                    for a in n.args[1:]:
                        if isinstance(a, ast.Dict):
                            namen |= {k.value for k in a.keys if isinstance(k, ast.Constant)}
                if f in ("_objekt", "_bid"):
                    namen |= {a.value for a in n.args[1:] if isinstance(a, ast.Constant)}
            if isinstance(n, ast.Assign):
                for z in n.targets:
                    if isinstance(z, ast.Subscript) and getattr(z.value, "id", "") == "fehler" and isinstance(z.slice, ast.Constant):
                        namen.add(z.slice.value)
    return namen


def test_jeder_feldname_des_servers_hat_einen_text():
    block = re.search(r"^  felder: \{(.*?)^  \w+: ", TEXTE, re.M | re.S).group(1)
    ui = set(re.findall(r"(\w+): '", block))
    namen = _feldnamen_des_servers()
    assert {"depot", "isin", "netto", "datum"} <= namen            # die Suche selbst findet die bekannten
    assert namen - ui == set(), "Feldnamen ohne Text in texte.js (felder)"


def test_fehlendes_depot_als_satz():
    assert re.search(r"feldPflicht: \{ depot: 'Wähl das Depot aus\.'", TEXTE)
