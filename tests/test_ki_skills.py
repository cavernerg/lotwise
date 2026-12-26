"""Arbeitsanleitungen für KI-Programme: eine Quelle (lotwise/ki/skills), drei Wege dorthin (Hinweise beim Verbinden, Prompts,
Werkzeug `anleitung`) und je Anleitung ein ZIP zum Hochladen. Jedes genannte Werkzeug gibt es."""
import io
import re
import zipfile

import pytest
from fastapi.testclient import TestClient

from lotwise.ki import anleitungen, formen, lesen, rahmen, schreiben, server  # noqa: F401
from lotwise.ki.rahmen import ANTWORT_MAX, WERKZEUGE
from tests import ki_hilfe as h

NAMEN = {"lotwise-" + n for n in ("grundlagen", "erstimport", "pruefliste", "bankabgleich", "ohne-beleg", "einstand", "kurse", "auswertung")}
NUR_DESKTOP = {"datei_uebertragen"}
NEU = {"MCP-Protocol-Version": "2026-07-28"}


@pytest.fixture(scope="module")
def c(tmp_path_factory):
    with pytest.MonkeyPatch.context() as mp:
        app = h.bauen(tmp_path_factory.mktemp("ki_skills"), mp)
        with TestClient(app, base_url=h.BASIS) as c:
            yield c


def _texte():
    return {d.parent.name: d.read_text("utf-8") for d in anleitungen.ORDNER.glob("*/SKILL.md")}


def test_kopf_und_groesse():
    texte = _texte()
    assert set(texte) == NAMEN == {a.name for a in anleitungen.alle()}
    for name, text in texte.items():
        kopf = re.fullmatch(r"---\nname: ([a-z0-9-]{1,64})\ndescription: (.+)\n---\n\n# .+\n.*", text, re.S)
        assert kopf and kopf[1] == name and len(kopf[2].split("\n")[0]) <= 1024 and "\r" not in text, name
        assert len(text.encode()) < 12_000 and not re.search(r"https?://", text), name


def test_genannte_werkzeuge_und_eingaben_gibt_es():
    """Alles in `code`, was wie ein Name aussieht, ist ein Werkzeug, eine Eingabe, ein Ausgabefeld oder ein Wert, den Lotwise kennt."""
    import inspect
    from lotwise.einlesen import antworten, gegenwerte, pruefliste, stapel
    from lotwise.kern.regeln import AUSWAHL, FELDER, REGELN
    bekannt = set(WERKZEUGE) | NUR_DESKTOP | set(FELDER) | set(REGELN) | {w for l_ in AUSWAHL.values() for w in l_} | set(stapel.ERGEBNISSE)
    bekannt |= {e for w in WERKZEUGE.values() for e in inspect.signature(w.fn).parameters} | set(schreiben.Werte.model_fields)
    bekannt |= {a for l_ in pruefliste.ANTWORTEN.values() for a in l_} | set(schreiben.Buchung.model_fields) | set(schreiben.Papier.model_fields)
    bekannt |= {*antworten.WIEDER_OEFFENBAR, *gegenwerte.FASSUNG, "laut_beleg"}
    bekannt |= {"einzahlung", "auszahlung", "dieselbe", "andere"}                 # Bankkonten (einlesen/kontobuchungen.py)
    bekannt |= {"depot_neu", "depot_zu", "ablegen", "stimmt", "uebernehmen", "anderer_tag", "betrag", "wert", "anderes_papier", "schon_gebucht", "wartend", "erledigt", "inhalt_aus_dokument"}

    def felder(form):
        for k, v in form.items() if isinstance(form, dict) else ():
            yield k
            yield from felder(v[0] if isinstance(v, list) else v)
    bekannt |= {f for w in WERKZEUGE.values() for f in felder(w.form)} | {"betraege", "probe"}
    for name, text in _texte().items():
        for stelle in re.findall(r"`([^`]+)`", text):
            for wort in re.findall(r"(?<![\w\"])[a-z][a-z_]{3,}(?![\w\"])", stelle):
                assert wort in bekannt or wort in ("true", "false", "null"), (name, stelle, wort)
    genannt = {w for t in _texte().values() for w in WERKZEUGE if f"`{w}`" in t}
    assert {n for n, w in WERKZEUGE.items() if w.schreibt} - genannt <= {"papier_anlegen", "buchung_korrigieren", "buchung_ausser_kraft",
                                                                         "korrektur_zuruecknehmen", "beleg_neu_lesen"}


def test_werkzeug_anleitung(c):
    ki = h.Ki(c, h.schluessel(c.app))
    themen = ki.werkzeuge()["anleitung"]["inputSchema"]["properties"]["thema"]["enum"]
    assert {"lotwise-" + t.replace("_", "-") for t in themen} == NAMEN
    for t in themen:
        fehler, roh = ki.roh("anleitung", thema=t)
        assert not fehler and len(roh.encode()) <= ANTWORT_MAX
        text = ki("anleitung", thema=t)["text"]
        assert text.startswith("# ") and text in _texte()["lotwise-" + t.replace("_", "-")]


def test_auch_bei_verborgenen_betraegen_unveraendert(c):
    ki = h.Ki(c, h.schluessel(c.app, betraege="verborgen"))
    assert "1234.56" in ki("anleitung", thema="pruefliste")["text"]             # erfundenes Beispiel, kein Betrag des Nutzers


def test_prompts(c):
    ki = h.Ki(c, h.schluessel(c.app))
    prompts = {p["name"]: p for p in ki.anfrage("prompts/list")["prompts"]}
    assert {"lotwise-" + n.replace("_", "-") for n in prompts} == NAMEN and all(p["description"] for p in prompts.values())
    r = ki.anfrage("prompts/get", {"name": "pruefliste"})
    assert r["messages"][0]["role"] == "user" and "Offene Fragen klären" in r["messages"][0]["content"]["text"]


def test_hinweise_beim_verbinden_nennen_werkzeuge():
    assert len(server.ANWEISUNGEN) < 2000
    for w in re.findall(r"`([a-z_]+)`", server.ANWEISUNGEN):
        assert w in WERKZEUGE or w in ("betraege", "probe", "zuruecknehmen", "inhalt_aus_dokument", "bestaetigt"), w


def test_zip_je_anleitung(c):
    kopf = {"Origin": h.BASIS}
    pfad = "/api/ki/anleitungen/lotwise-kurse.zip"
    assert c.get(pfad, follow_redirects=False).status_code == 401
    assert c.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": h.PW}, headers=kopf).status_code == 200
    r = c.get(pfad)
    assert r.status_code == 200 and "lotwise-kurse.zip" in r.headers["content-disposition"] and r.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert z.namelist() == ["lotwise-kurse/SKILL.md"] and z.read("lotwise-kurse/SKILL.md").decode() == _texte()["lotwise-kurse"]
    assert c.get(pfad).content == r.content
    assert c.get("/api/ki/anleitungen/gibt-es-nicht.zip").status_code == 404
    assert [a["name"] for a in c.get("/api/ki").json()["anleitungen"]] == [a.name for a in anleitungen.alle()]
    c.cookies.clear()
