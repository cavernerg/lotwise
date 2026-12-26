"""Skills direkt vom MCP-Server (Erweiterung io.modelcontextprotocol/skills, SEP-2640): Liste, Eintrag und Datei passen zusammen,
nichts außer den acht Anleitungen ist erreichbar, und Programme mit älteren Fassungen des Protokolls merken nichts davon."""
import hashlib
import json
import logging
from typing import Any

import anyio
import pytest
from fastapi.testclient import TestClient

from lotwise.ki import anleitungen, rahmen, zugang
from tests import ki_hilfe as h
from tests.test_web_falsche_eingaben import FALSCH

SKILLS = "io.modelcontextprotocol/skills"
NEU, ALT = "2026-07-28", ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
URIS = [f"skill://{a.name}/SKILL.md" for a in anleitungen.alle()]
KURSE = "skill://lotwise-kurse/SKILL.md"


@pytest.fixture
def app(tmp_path, monkeypatch):
    return h.bauen(tmp_path, monkeypatch)


@pytest.fixture
def c(app):
    with TestClient(app, base_url=h.BASIS) as c:
        yield c


def roh(c, klartext, methode, params=None):
    """Eine Anfrage in der neuen Fassung, wie ein Programm sie schickt, auch mit Werten, die keine Bibliothek abschickt."""
    from mcp.shared.inbound import encode_header_value
    params = params or {}
    meta = {"io.modelcontextprotocol/protocolVersion": NEU, "io.modelcontextprotocol/clientInfo": {"name": "t", "version": "1"},
            "io.modelcontextprotocol/clientCapabilities": {}}
    kopf = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json", "MCP-Protocol-Version": NEU, "Mcp-Method": methode}
    if klartext:
        kopf["Authorization"] = f"Bearer {klartext}"
    if isinstance(uri := params.get("uri"), str):
        kopf["Mcp-Name"] = encode_header_value(uri.encode("utf-8", "replace").decode())
    return c.post("/mcp", content=json.dumps({"jsonrpc": "2.0", "id": 1, "method": methode, "params": {**params, "_meta": meta}}), headers=kopf)


def gut(r):
    assert r.status_code == 200 and "result" in r.json(), (r.status_code, r.text[:500])
    return r.json()["result"]


def abgelehnt(r, code=-32602):
    assert r.status_code < 500 and r.json()["error"]["code"] == code, (r.status_code, r.text[:500])
    return r.json()["error"]


def nutzung(app):
    return {n["werkzeug"]: (n["aufrufe"], n["abgelehnt"]) for n in zugang.liste(app.state.konten, 1)[0]["nutzung"]}


# --- Auslieferung ---

def test_programm_des_sdk_findet_und_laedt_alle_acht(app):
    """Der Weg eines echten Programms: Fassung aushandeln, Erweiterung sehen, Liste holen, Datei laden, Größe und Prüfsumme vergleichen."""
    import httpx2
    from mcp.client import Client
    from mcp.client.streamable_http import streamable_http_client
    from mcp.types import CacheableResult, PaginatedRequestParams, RequestParams
    from mcp import Method

    class Uri(RequestParams):
        uri: str

    class Liste(CacheableResult):
        skills: list[dict[str, Any]]

    class Einer(CacheableResult):
        skill: dict[str, Any]
    t = h.schluessel(app)

    async def lauf():
        async with app.router.lifespan_context(app):
            async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url=h.BASIS, headers={"Authorization": f"Bearer {t}"}) as http:
                async with Client(streamable_http_client(h.BASIS + "/mcp", http_client=http)) as p:
                    assert p.protocol_version == NEU
                    assert p.server_capabilities.extensions == {SKILLS: {}} and p.server_capabilities.resources is not None
                    skills = (await p.request(Method("skills/list", PaginatedRequestParams, Liste), PaginatedRequestParams())).skills
                    for s in skills:
                        assert (await p.request(Method("skills/get", Uri, Einer), Uri(uri=s["uri"]))).skill == s
                        for datei in s["resources"]:
                            (inhalt,) = (await p.read_resource(datei["uri"])).contents
                            daten = inhalt.text.encode()
                            assert inhalt.uri == datei["uri"] and inhalt.mime_type == "text/markdown"
                            assert len(daten) == datei["size"] and "sha256:" + hashlib.sha256(daten).hexdigest() == datei["digest"]
                    return skills, [r.uri for r in (await p.list_resources()).resources]
    skills, dateien = anyio.run(lauf)
    assert [s["uri"] for s in skills] == URIS == dateien and len(URIS) == 8


def test_ausgeliefert_wird_die_eine_quelle(app, c):
    t = h.schluessel(app)
    skills = gut(roh(c, t, "skills/list"))["skills"]
    for s, a in zip(skills, anleitungen.alle(), strict=True):
        assert set(s) == {"uri", "frontmatter", "resources"} and s["frontmatter"] == {"name": a.name, "description": a.beschreibung}
        assert [d["uri"] for d in s["resources"]] == [s["uri"]]
        text = gut(roh(c, t, "resources/read", {"uri": s["uri"]}))["contents"][0]["text"]
        assert text.encode() == a.datei == (anleitungen.ORDNER / a.name / "SKILL.md").read_bytes()
    # Das Verzeichnis ist vollständig: Eine weitere Datei im Ordner müsste mit ausgeliefert werden
    assert {p.relative_to(anleitungen.ORDNER).as_posix() for p in anleitungen.ORDNER.rglob("*") if p.is_file()} == {f"{a.name}/SKILL.md" for a in anleitungen.alle()}


def test_pflichtangaben_der_antworten(app, c):
    t = h.schluessel(app)
    for methode, params in (("skills/list", {}), ("skills/get", {"uri": KURSE}), ("resources/read", {"uri": KURSE}), ("resources/list", {})):
        r = gut(roh(c, t, methode, params))
        assert r["resultType"] == "complete" and type(r["ttlMs"]) is int and r["cacheScope"] == "private", methode
    r = gut(roh(c, t, "server/discover"))
    assert NEU in r["supportedVersions"] and r["capabilities"]["extensions"] == {SKILLS: {}} and "resources" in r["capabilities"]


def test_kopf_liest_jedes_programm_gleich():
    """Das Programm liest den Kopf als YAML und vergleicht ihn mit der Liste. Ein Wert ohne Anführungszeichen ist nur dann derselbe Text,
    wenn nichts darin für YAML etwas bedeutet. Und er sagt, wann der Skill zu laden ist."""
    for a in anleitungen.alle():
        b = a.beschreibung
        assert b == b.strip() and b[0].isalpha() and not any(x in b for x in (": ", " #", "---", "&")) and not b.endswith(":"), a.name
        assert "Nutze dies" in b or "Zuerst lesen, bevor" in b, a.name


def test_fuer_jedes_konto_dasselbe(app, c):
    a, b = h.schluessel(app, "schreiben"), h.schluessel(app, betraege="verborgen", konto=2)
    for methode, params in (("skills/list", {}), ("resources/list", {}), *(("resources/read", {"uri": u}) for u in URIS)):
        assert gut(roh(c, a, methode, params)) == gut(roh(c, b, methode, params))


# --- Ältere Fassungen ---

@pytest.mark.parametrize("fassung", ALT)
def test_aeltere_programme_wie_bisher(app, c, fassung):
    p = h.Ki(c, h.schluessel(app))
    r = p.anfrage("initialize", {"protocolVersion": fassung, "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
    assert r["protocolVersion"] == fassung and "extensions" not in r["capabilities"] and "anleitung" in r["instructions"]
    p.kopf["MCP-Protocol-Version"] = fassung
    assert "zustand" in p.werkzeuge() and p("anleitung", thema="kurse")["text"].startswith("# ")
    assert len(p.anfrage("prompts/list")["prompts"]) == 8
    assert "# Kurse" in p.anfrage("prompts/get", {"name": "kurse"})["messages"][0]["content"]["text"]
    assert p.anfrage("resources/list")["resources"] == []
    assert p.post("resources/read", {"uri": KURSE}).json()["error"]["code"] == -32602
    for methode in ("skills/list", "skills/get"):
        assert p.post(methode, {"uri": KURSE}).json()["error"]["code"] == -32601


def test_neue_fassung_behaelt_prompts_und_werkzeug(app, c):
    t = h.schluessel(app)
    assert len(gut(roh(c, t, "prompts/list"))["prompts"]) == 8
    assert "anleitung" in [w["name"] for w in gut(roh(c, t, "tools/list"))["tools"]]


# --- Nur mit Schlüssel ---

ALLE = (("skills/list", {}), ("skills/get", {"uri": KURSE}), ("resources/list", {}), ("resources/read", {"uri": KURSE}))


def test_nur_mit_gueltigem_schluessel_und_schalter(app, c):
    t, k = h.schluessel(app), app.state.konten

    def gesperrt(klartext):
        for methode, params in (*ALLE, ("server/discover", {})):
            r = roh(c, klartext, methode, params)
            assert r.status_code == 401 and r.content == b"", methode
    gesperrt(None)
    gesperrt("lw_" + "a" * 52)
    zugang.einstellen(k, 1, erlaubt=False)
    gesperrt(t)
    zugang.einstellen(k, 1, erlaubt=True)
    for methode, params in (*ALLE, ("server/discover", {})):
        gut(roh(c, t, methode, params))                                 # ein Leseschlüssel reicht
    zugang.widerrufen(k, 1, zugang.liste(k, 1)[0]["id"])
    gesperrt(t)


def test_betreiber_schaltet_auch_die_skills_ab(tmp_path, monkeypatch):
    app = h.bauen(tmp_path, monkeypatch, LOTWISE_KI="aus")
    with TestClient(app, base_url=h.BASIS) as c:
        for methode, params in (*ALLE, ("server/discover", {})):
            r = roh(c, h.schluessel(app), methode, params)
            assert r.status_code == 404 and r.content == b"", methode


# --- Nur die acht Dateien ---

FREMD = ["", " ", "/", "skill://", "skill:///", "skill://lotwise-kurse", "skill://lotwise-kurse/", "skill://lotwise-kurse/SKILL.md/", "skill://lotwise-kurse//SKILL.md",
         "skill://lotwise-kurse/./SKILL.md", "skill://lotwise-kurse/../lotwise-kurse/SKILL.md", "skill://lotwise-kurse/../../dauerhaft.py", "skill://../dauerhaft.py",
         "skill://lotwise-kurse/..%2f..%2f" + "dauerhaft.py", KURSE.replace("/S", "%2fS"), KURSE.replace("/S", "/%53"), "skill://lotwise-kurse/%2e%2e/%2e%2e/dauerhaft.py",
         "skill://lotwise-kurse/%252e%252e/dauerhaft.py", "skill://lotwise-kurse\\SKILL.md", "skill:\\\\lotwise-kurse\\SKILL.md", "skill://lotwise-kurse/..\\..\\dauerhaft.py",
         "SKILL://lotwise-kurse/SKILL.md", "skill://LOTWISE-KURSE/SKILL.md", KURSE.lower(), KURSE + " ", " " + KURSE, KURSE + "\n",
         KURSE + "?x=1", KURSE + "#a", KURSE + "::$DATA", "skill://a@lotwise-kurse/SKILL.md", "skill://lotwise-kurse:80/SKILL.md", "skill://lotwise‐kurse/SKILL.md",
         "/etc/passwd", "C:\\Windows\\win.ini", "C:/Windows/win.ini", "\\\\rechner\\freigabe\\x", "//rechner/freigabe/x", "file:///etc/passwd", "file://C:/Windows/win.ini",
         "http://127.0.0.1/", "https://example.org/SKILL.md", "ui://lotwise-kurse/SKILL.md", "lotwise-kurse/SKILL.md", "lotwise-kurse", "SKILL.md", "CON", "NUL",
         "skill://" + "a" * 100_000 + "/SKILL.md", "skill://" + "../" * 50_000 + "SKILL.md", "skill://{name}/SKILL.md", "skill://*/SKILL.md", "💶"]


@pytest.mark.parametrize("methode", ["skills/get", "resources/read"])
def test_fremde_adressen_sind_unbekannt(app, c, methode, monkeypatch, caplog):
    from pathlib import Path
    t = h.schluessel(app)
    anleitungen.alle()

    def nie(*a, **kw):
        raise AssertionError("Dateizugriff aus einer Anfrage")
    monkeypatch.setattr(Path, "read_bytes", nie)
    monkeypatch.setattr(Path, "read_text", nie)
    texte = set()
    with caplog.at_level(logging.WARNING):
        for uri in FREMD:
            f = abgelehnt(roh(c, t, methode, {"uri": uri}))
            assert "data" not in f and len(f["message"]) < 200, uri[:80]              # nichts aus der Anfrage kommt zurück
            texte.add(f["message"])
        gut(roh(c, t, methode, {"uri": KURSE}))
    assert len(texte) == 1 and not [r for r in caplog.records if r.levelno >= logging.WARNING]


@pytest.mark.parametrize("methode", ["skills/get", "resources/read"])
@pytest.mark.parametrize("params", [{}, {"uri": None}, {"uri": 1}, {"uri": 2**70}, {"uri": 1.5}, {"uri": True}, {"uri": [KURSE]}, {"uri": {"uri": KURSE}},
                                    {"uri": KURSE + "\ud800"}, {"uri": "\udfff"}, {"uri": KURSE + "\x00"}])
def test_falsche_typen(app, c, methode, params):
    r = roh(c, h.schluessel(app), methode, params)
    # Ein halbes Zeichen macht schon die Nachricht ungültig (-32700), bevor es eine Methode gibt
    assert r.status_code < 500 and r.json()["error"]["code"] in (-32602, -32700, -32600, -32020), (r.status_code, r.text[:300])


@pytest.mark.parametrize("params", [{"cursor": "x"}, {"cursor": ""}, {"cursor": "a" * 100_000}, {"cursor": 1}, {"cursor": 2**70}, {"cursor": []}, {"cursor": {}}])
@pytest.mark.parametrize("methode", ["skills/list", "resources/list"])
def test_liste_hat_nur_eine_seite(app, c, methode, params):
    abgelehnt(roh(c, h.schluessel(app), methode, params))


def test_eingangspruefung_greift(app, c):
    """Auch in Angaben, die keine der Methoden kennt; bekannte Dateien gibt es dann nicht."""
    t = h.schluessel(app)
    for methode, params in ALLE:
        abgelehnt(roh(c, t, methode, {**params, "fremd": {"tief": [2**70]}}))
        gut(roh(c, t, methode, {**params, "fremd": "x"}))                  # Unbekanntes übergeht das Protokoll


@pytest.mark.parametrize("methode,feld", [("skills/list", "cursor"), ("skills/get", "uri"), ("resources/list", "cursor"), ("resources/read", "uri"), ("tools/list", "cursor")])
def test_rundlauf_falscher_eingaben(app, c, monkeypatch, caplog, methode, feld):
    """Dieselben falschen Werte wie an jeder Route der Oberfläche: immer eine Erklärung, nie ein Fehler im Server."""
    t, schlecht = h.schluessel(app), []
    monkeypatch.setattr(rahmen, "JE_MINUTE", 10_000)
    with caplog.at_level(logging.ERROR):
        for wert in FALSCH:
            for params in ({feld: wert}, {feld: KURSE, "fremd": wert}, {"fremd": {"tief": [wert]}}, {"fremd": {str(wert)[:50]: 1}}):
                r = roh(c, t, methode, params)
                if r.status_code >= 500 or not {"result", "error"} & r.json().keys() or r.json().get("error", {}).get("code") == -32603:
                    schlecht.append((params, r.status_code, r.text[:200]))
    assert schlecht == [] and not [x for x in caplog.records if x.levelno >= logging.ERROR]


@pytest.mark.parametrize("fremd", [["x"] * 200_000, [[]] * 200_000, {f"k{i}": "x" for i in range(60_000)}, [["x"] * 900] * 200], ids=["texte", "listen", "objekt", "tief"])
@pytest.mark.parametrize("methode,params", [*ALLE, ("tools/list", {})])
def test_grosse_anfrage_bricht_frueh_ab(app, c, monkeypatch, methode, params, fremd):
    """Die Prüfung läuft in der Ereignisschleife: Was sie ansieht, ist begrenzt, und das SDK kopiert die Anfrage danach nicht mehr."""
    from mcp.server import _method_middleware
    from lotwise.web import eingaben
    t, gesehen, kopiert = h.schluessel(app), [], []

    class Zaehler:
        muster = eingaben.HALB

        def search(self, w):
            gesehen.append(1)
            return self.muster.search(w)
    monkeypatch.setattr(eingaben, "HALB", Zaehler())
    monkeypatch.setattr(_method_middleware, "copy_containers", lambda x: kopiert.append(1) or x)
    for voll in ({**params, "fremd": fremd}, {**params, **fremd} if isinstance(fremd, dict) else {**params, "a": 1, "fremd": fremd}):
        gesehen.clear()
        assert "zu groß" in abgelehnt(roh(c, t, methode, voll))["message"]
        assert len(gesehen) <= 1000 and not kopiert
    assert nutzung(app) == {"unbekannt": (2, 2)}


def test_abgelehnte_anfragen_zaehlen_zur_grenze(app, c, monkeypatch):
    p = h.Ki(c, h.schluessel(app))
    monkeypatch.setattr(rahmen, "JE_MINUTE", 3)
    for methode in ("skills/list", "tools/list", "resources/list"):
        abgelehnt(roh(c, p.klartext, methode, {"fremd": [1] * 5000}))
    assert "Sekunden" in abgelehnt(roh(c, p.klartext, "skills/list", {"fremd": [1] * 5000}), -32000)["message"]
    assert p.fehler("zustand")["code"] == "bremse"
    gut(roh(c, p.klartext, "skills/list"))                                     # Nachsehen selbst bleibt frei


@pytest.mark.parametrize("fassung", ALT)
def test_initialize_ohne_id_bleibt_still(app, c, fassung, caplog):
    p = h.Ki(c, h.schluessel(app))
    caplog.clear()
    r = c.post("/mcp", json={"jsonrpc": "2.0", "method": "initialize", "params": {"protocolVersion": fassung, "capabilities": {},
               "clientInfo": {"name": "t", "version": "1"}}}, headers={**p.kopf, "MCP-Protocol-Version": fassung})
    assert r.status_code == 202 and not [x for x in caplog.records if x.levelno >= logging.WARNING]


# --- Zählen und bremsen ---

def test_laden_zaehlt_wie_ein_lesender_aufruf(app, c):
    t = h.schluessel(app)
    roh(c, t, "skills/list"), roh(c, t, "skills/get", {"uri": KURSE}), roh(c, t, "resources/read", {"uri": "skill://x/SKILL.md"})
    assert nutzung(app) == {}                                                  # Nachsehen zählt nicht, wie tools/list
    roh(c, t, "resources/read", {"uri": KURSE}), roh(c, t, "resources/read", {"uri": URIS[0]})
    assert nutzung(app) == {"skill": (2, 0)}


def test_laden_zaehlt_zur_grenze_des_schluessels(app, c, monkeypatch):
    p = h.Ki(c, h.schluessel(app))
    monkeypatch.setattr(rahmen, "JE_MINUTE", 3)
    for _ in range(3):
        gut(roh(c, p.klartext, "resources/read", {"uri": KURSE}))
    assert "Sekunden" in abgelehnt(roh(c, p.klartext, "resources/read", {"uri": KURSE}), -32000)["message"]
    assert p.fehler("zustand")["code"] == "bremse"
    gut(roh(c, h.schluessel(app, konto=2), "resources/read", {"uri": KURSE}))


def test_laden_geht_auch_wenn_das_zaehlen_scheitert(app, c, monkeypatch):
    monkeypatch.setattr(zugang, "vermerken", lambda *a: 1 / 0)
    gut(roh(c, h.schluessel(app), "resources/read", {"uri": KURSE}))
