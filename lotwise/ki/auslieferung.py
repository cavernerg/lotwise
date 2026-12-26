"""Die Arbeitsanleitungen als Skills direkt vom MCP-Server: Erweiterung io.modelcontextprotocol/skills (SEP-2640), ab Fassung 2026-07-28.

Ausgeliefert wird nur, was beim Start aus anleitungen.py in den beiden Verzeichnissen von `Skills` steht. Die Adresse aus der Anfrage ist allein ein
Schlüssel darin, Zeichen für Zeichen verglichen: Sie wird nie zerlegt, entschlüsselt oder zu einem Pfad. Alles andere
ergibt denselben Fehler, ohne die Adresse zu wiederholen. Ältere Fassungen sehen von alldem nichts."""
import hashlib
from typing import Any

from mcp import Method
from mcp.server.extension import ResourceProvider
from mcp.shared.exceptions import MCPError
from mcp.types import INVALID_PARAMS, CacheableResult, PaginatedRequestParams, ReadResourceResult, RequestParams, Resource, TextResourceContents

from lotwise.ki import anleitungen

FASSUNGEN = frozenset({"2026-07-28"})
FRISCH = {"ttl_ms": 300_000, "cache_scope": "private"}       # nach einem Update passt die Prüfsumme nicht mehr, dann fragt das Programm neu


class Adresse(RequestParams):
    uri: str


class Liste(CacheableResult):
    skills: list[dict[str, Any]]


class Eintrag(CacheableResult):
    skill: dict[str, Any]


def _eintrag(a):
    uri = f"skill://{a.name}/SKILL.md"
    return uri, {"uri": uri, "frontmatter": {"name": a.name, "description": a.beschreibung},
                 "resources": [{"uri": uri, "digest": "sha256:" + hashlib.sha256(a.datei).hexdigest(), "size": len(a.datei)}]}


def _finde(verzeichnis, uri):
    if uri not in verzeichnis:
        raise MCPError(INVALID_PARAMS, "Unter dieser Adresse gibt es hier keinen Skill. skills/list nennt alle.")
    return verzeichnis[uri]


def _eine_seite(cursor):
    if cursor is not None:                                   # nie ein nextCursor genannt, also ist jeder Cursor unbekannt
        raise MCPError(INVALID_PARAMS, "Diese Liste hat nur eine Seite.")


async def nur_neue_fassung(ctx, call_next):
    """`initialize` gibt es nur in den älteren Fassungen. Das SDK nennt die Erweiterung auch dort; dort bedienen wir sie nicht."""
    r = await call_next(ctx)
    if ctx.method == "initialize" and r is not None:         # ohne `id` gibt es keine Antwort
        r["capabilities"].pop("extensions", None)
    return r


class Skills(ResourceProvider):
    """`zugang(ctx)` scheitert ohne geprüften Schlüssel; `zaehlen(ctx)` zählt das Laden eines Skills zu den Aufrufen des Schlüssels.
    Größe und Inhalt der Anfrage hat server.py schon geprüft (`eingang`)."""
    identifier = "io.modelcontextprotocol/skills"

    def __init__(self, zugang, zaehlen):
        self.zugang, self.zaehlen = zugang, zaehlen
        self.eintraege = dict(_eintrag(a) for a in anleitungen.alle())
        self.dateien = {uri: a.datei.decode("utf-8") for uri, a in zip(self.eintraege, anleitungen.alle(), strict=True)}
        self.verzeichnis = [Resource(uri=uri, name=a.name, title=a.titel, description=a.beschreibung, mime_type="text/markdown", size=len(a.datei))
                            for uri, a in zip(self.eintraege, anleitungen.alle(), strict=True)]

    def methods(self):
        return [Method("skills/list", PaginatedRequestParams, Liste).server_binding(self.liste, protocol_versions=FASSUNGEN),
                Method("skills/get", Adresse, Eintrag).server_binding(self.eintrag, protocol_versions=FASSUNGEN)]

    async def liste(self, ctx, params):
        self.zugang(ctx)
        _eine_seite(params.cursor)
        return Liste(skills=list(self.eintraege.values()), **FRISCH)

    async def eintrag(self, ctx, params):
        self.zugang(ctx)
        return Eintrag(skill=_finde(self.eintraege, params.uri), **FRISCH)

    async def list_resources(self, ctx):
        if ctx.protocol_version not in FASSUNGEN:
            return None
        self.zugang(ctx)
        _eine_seite((ctx.params or {}).get("cursor"))
        return self.verzeichnis

    async def read_resource(self, ctx, params):
        if ctx.protocol_version not in FASSUNGEN:
            return None
        self.zugang(ctx)
        text = _finde(self.dateien, params.uri)
        await self.zaehlen(ctx)
        return ReadResourceResult(contents=[TextResourceContents(uri=params.uri, text=text, mime_type="text/markdown")], **FRISCH)
