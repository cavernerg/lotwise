"""Vier Regeln für jede Frage (docs/gestaltung.md, Abschnitt 15, „Vier Regeln für jede Antwort“), geprüft über alle Muster:

1. Was Lotwise schätzt oder errechnet, ist nie der Hauptknopf und nie stillschweigend vorausgefüllt; der Knopf oder das Feld sagt es.
2. Nennen Quelle und Lotwise verschiedene Werte, gibt es für jeden der beiden eine Antwort.
3. Betrifft eine Antwort mehrere Zeilen oder Buchungen, stehen alle da, und der Knopf nennt die Werte. Bei zwei Fassungen eines Kontoauszugs
   stehen die Zeilen da, in denen sie sich unterscheiden, und die Knöpfe nennen diese Zahlungen.
4. Zwei Antworten einer Frage führen nie zum selben Ergebnis.

Eine neue Frageart braucht nur ihr Muster in tests/fragen_muster.py. Ausnahmen stehen hier mit ihrem Grund und in der Richtlinie."""
import collections
import contextlib
import hashlib
import json
import re
import sqlite3
from pathlib import Path

import pytest

from lotwise import db
from lotwise.einlesen import antworten
from lotwise.kern import buchen
from tests import fragen_muster as F
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_fragen_aufbau import TEILE, muster  # noqa: F401

pytestmark = pytest.mark.frist(600)
BETRAG = re.compile(r"\d{1,3}(?:\.\d{3})*,\d\d (?:€|[A-Z]{3})")
TAG = re.compile(r"\d\d\.\d\d\.\d{4}")
HERKUNFT = re.compile(r"geschätzt|Börsenwert|Börsenkurs|Tag des Depotauszugs|Vorgeschlagen|laut ", re.I)

# Regel 2: Hier ist der andere Wert keine Antwort. Der Grund steht dabei, in der Richtlinie stehen dieselben Ausnahmen
OHNE_GEGENWERT = {
    "bestand_abweichung": "Der Bestand ist eine Summe: Man trägt den fehlenden Vorgang ein oder nimmt den Unterschied hin.",
    "eingang_ohne_beleg": "Der Bestand ist eine Summe: Man trägt den fehlenden Vorgang ein oder nimmt den Unterschied hin.",
    "wahl": "Der Bestand ist eine Summe: Man trägt den fehlenden Vorgang ein oder nimmt den Unterschied hin.",
    "eingang_ohne_beleg/teilstorno": "Ein Storno trägt seinen eigenen Tag.",
    "doppelt_verdacht/anderes_depot": "Eine Buchung in einem anderen Depot ändert man dort; der Link daneben führt hin.",
    "doppelt_verdacht/kontobuchung": "Auf dem Bankkonto gilt, was der Kontoauszug nennt; die eigene Buchung bleibt nur, wenn es eine andere Zahlung ist.",
    "doppelt_verdacht/neuabrechnung": "Bis das Storno kommt, gilt die alte Abrechnung von selbst; dafür braucht es keine Antwort.",
}
# Nur das ist ein Wert, den man nehmen kann. Name, Kennnummer, Währung und Text sagen, worum es geht
WERTE = ("tag", "betrag", "kurs", "stueck")

SAMMELN = """() => { const f = document.querySelector('#pfall'), sicht = n => n.checkVisibility(), text = n => n.innerText.replace(/\\s+/g, ' ').trim();
  const nah = n => { const k = n.closest('.vorschlag, .fr-weg, .formular, .feldgruppe') || n.parentElement, danach = k.nextElementSibling; return text(k) + (danach && danach.matches('.hilfe') ? ' ' + text(danach) : ''); };
  return { bekannt: [...f.querySelectorAll('.fr-quelle, .fr-eintrag')].map(n => n.textContent.replace(/\\s+/g, ' ')).join(' | '), satz: [...f.querySelectorAll('.vorschlag p')].filter(sicht).map(text),
    knoepfe: [...f.querySelectorAll('[data-antwort],[data-vorschlag]')].filter(sicht).map((n, i) => ({ text: text(n), haupt: n.classList.contains('haupt'), zu: n.disabled, antwort: n.dataset.antwort || null, vorschlag: n.dataset.vorschlag ?? null,
      passt: /passt zu den Angaben der Bank/.test(n.closest('.vorschlag') ? text(n.closest('.vorschlag')) : '') })),
    felder: [...f.querySelectorAll('input:not([type=radio]):not([type=checkbox]):not([type=file]), select')].filter(sicht).filter(n => n.value).map(n => ({ name: n.name || n.id, art: n.type, wert: n.matches('select') ? text(n.selectedOptions[0]) : n.value, nah: nah(n) })),
    eintraege: f.querySelectorAll('.fr-eintrag table').length } }"""

VORGEWAEHLT = """() => [...document.querySelectorAll('#pfall input[type=radio]:checked')].filter(n => document.querySelectorAll(`#pfall input[type=radio][name="${n.name}"]`).length > 1)
  .map(n => n.closest('label').innerText.replace(/\\s+/g, ' ').trim())"""


def _de(tag):
    return f"{tag[8:10]}.{tag[5:7]}.{tag[:4]}"


def _zahl(x):
    ganz, _, rest = f"{abs(float(x)):.2f}".partition(".")
    return f"{int(ganz):,}".replace(",", ".") + "," + rest


def _formen(a):
    """Wie der Wert einer Angabe auf einem Knopf stehen kann."""
    w, typ = a["wert"], a["typ"]
    if typ == "tag":
        return [_de(w)]
    if typ in ("betrag", "kurs"):
        return [_zahl(w), f"{float(w):.4f}".rstrip("0").rstrip(".").replace(".", ",")]
    if typ == "stueck":
        return [f"{float(w):g}".replace(".", ",") + " Stück"]
    return [str(w)]


def _geschaetzt(p, v):
    """Was an diesem Vorschlag geschätzt ist, aus den Daten der Frage abgeleitet und nicht aus dem Kennzeichen des Servers."""
    b, d = (v.get("werte") or {}).get("buchung") or v.get("bucht") or {}, p["daten"] or {}
    return {*(["preis"] if b.get("einstand_quelle") in ("marktwert", "steuer") else []),
            *(["tag"] if b.get("datum") and b["datum"] == d.get("stichtag") != (d.get("vorschlag") or {}).get("datum") else [])}


def _regel_1(p, a):
    aus, vs = [], p["vorschlaege"]
    for k in a["knoepfe"]:
        if k["haupt"] and not k["zu"]:
            fremd = [w for w in BETRAG.findall(k["text"]) + TAG.findall(k["text"]) if w not in a["bekannt"]]
            if fremd:
                aus.append(f"Hauptknopf „{k['text']}“ nennt {fremd}, was weder Quelle noch Lotwise zeigt")
        if k["vorschlag"] is None:
            continue
        v = vs[int(k["vorschlag"])]
        g, art = _geschaetzt(p, v), ((v.get("werte") or {}).get("buchung") or {}).get("art")
        if g and k["haupt"]:
            aus.append(f"geschätzt ({sorted(g)}) und doch der Hauptknopf: „{k['text']}“")
        if g and "geschätzt" not in k["text"] and not (g == {"preis"} and "Börsenwert" in k["text"]):
            aus.append(f"„{k['text']}“ sagt nicht, dass {sorted(g)} geschätzt ist")
        if k["passt"] and (g or art == "split" and p["unterart"] == "split" and v["antwort"] != "wie_vorschlag"):
            aus.append(f"„passt zu den Angaben der Bank“ bei geschätztem {sorted(g)}: „{k['text']}“")
    aus += [f"von mehreren ist „{t}“ schon gewählt" for t in a["vorgewaehlt"]]
    for f in a["felder"]:
        wert = _de(f["wert"]) if f["art"] == "date" else f["wert"]
        if wert not in a["bekannt"] and wert not in p["_text"] and not HERKUNFT.search(f["nah"]):
            aus.append(f"Feld {f['name']} ist mit „{wert}“ vorausgefüllt, ohne zu sagen, woher")
    return aus


def _regel_2(p, a, name):
    if name in OHNE_GEGENWERT:
        return []
    seiten = {"Quelle": [x for x in (p["quelle"] or {}).get("angaben") or [] if x.get("abweichend") and x["typ"] in WERTE],
              "Lotwise": [x for e in (p["eintrag"] or {}).get("eintraege") or [] for x in e["angaben"] if x.get("abweichend") and x["typ"] in WERTE]}
    if not all(seiten.values()):
        return []
    knoepfe = " | ".join(k["text"] for k in a["knoepfe"] if k["antwort"] != "weiterer")          # „zusätzlich eintragen“ nimmt den Wert nicht, es bucht ihn dazu
    aus = []
    for seite, angaben in seiten.items():
        if not any(w in knoepfe for x in angaben for w in _formen(x)):
            aus.append(f"keine Antwort nimmt den Wert aus {seite}: {[_formen(x)[0] for x in angaben]}; Knöpfe: {knoepfe}")
    return aus


def _anders(pfad, p):
    """Zwei Fassungen eines Kontoauszugs: die Beträge der Zeilen, die nur die eine oder nur die andere hat, aus dem Gelesenen selbst."""
    if (p["art"], p["unterart"]) != ("doppelt_verdacht", "fassung"):
        return []
    with contextlib.closing(sqlite3.connect(pfad)) as c:
        def zeilen(dok):
            r = c.execute("SELECT daten FROM extrakt WHERE dokument_id = ? ORDER BY id DESC LIMIT 1", (dok,)).fetchone()
            return collections.Counter((z["buchungstag"], z["betrag"]) for z in json.loads(r[0]).get("konto_umsaetze") or []) if r else collections.Counter()
        neu, alt = zeilen(p["dokument_id"]), zeilen((p["daten"] or {}).get("dokument_id"))
    return [[_zahl(b) for _, b in x.elements()] for x in (alt - neu, neu - alt)] if neu and alt else []


def _regel_3(p, a, anders=()):
    aus = [f"Zeile über {b} fehlt in der Frage" for seite in anders for b in seite if b not in a["bekannt"]]
    if anders and all(len(x) == 1 for x in anders):
        for antwort, soll in (("weiterer", [anders[0][0], anders[1][0]]), ("auszug_neu", anders[1]), ("fassung", anders[0])):
            aus += [f"„{k['text']}“ nennt nicht {soll}" for k in a["knoepfe"] if k["antwort"] == antwort and not all(b in k["text"] for b in soll)]
    n = len((p["eintrag"] or {}).get("eintraege") or [])
    if n > a["eintraege"] > 0:
        aus.append(f"{n} Buchungen, zu sehen sind {a['eintraege']}")
    for k in a["knoepfe"]:
        if re.search(r"\b(alle|beide)\b", k["text"], re.I) and not BETRAG.search(k["text"]) and not k["text"].endswith("…") and "(" not in k["text"]:
            aus.append(f"„{k['text']}“ nennt die Werte nicht")
    return aus


def _worte(p):
    """„Stichtag“ ist ein Wort der Bank: Hier heißt er „Tag des Depotauszugs“. Auch Zugeklapptes und Erklärungen zählen."""
    return [f"„{t}“ steht in der Frage" for t in sorted(set(re.findall(r"\w*[Ss]tichtag\w*", p.locator("#pfall").evaluate("n => n.textContent"))))]


OHNE = {"pruefpunkt", "korrektur", "kontobuchung_verlauf", "kontobewegung_verlauf", "extrakt", "lauf", "beleg_bezug", "dokument", "beleg_schluessel", "devisenkurs",
        "abgleich", "kontobuchung", "kontoauszug", "kontobewegung_fundstelle", "sqlite_sequence", "ki_vorgang", "ki_ziel"}


def _stand(c, dok):
    """Was nach einer Antwort gilt: alles, was zählt, dazu, ob der Beleg an einer Buchung liegt oder beiseitegelegt ist."""
    aus = []
    for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name").fetchall():
        if t in OHNE:
            continue
        ohne = {"id", "erstellt", "notiz", "geholt", "bewegung_id"} | ({"wert_stand"} if t == "einstellung" else set())
        spalten = [r[1] for r in c.execute(f"PRAGMA table_info({t})") if r[1] not in ohne]
        wo = " WHERE aktiv = 1" if t == "buchung" else " WHERE status <> 'ok' OR quelle <> 'yahoo'" if t == "kurs" else " WHERE schluessel NOT IN ('datenstand')" if t == "einstellung" else ""
        aus.append((t, sorted(map(repr, (tuple(r) for r in c.execute(f"SELECT {','.join(spalten)} FROM {t}{wo}"))))))
    # von Hand Eingetragenes zählt, solange es nicht zurückgenommen und nicht dieselbe Zahlung wie eine Zeile des Auszugs ist
    aus.append(("von Hand", [tuple(r) for r in c.execute("SELECT konto, art, datum, betrag_kw FROM kontobuchung WHERE aktiv = 1 AND dieselbe IS NULL ORDER BY id")]))
    if dok:
        r = c.execute("SELECT coalesce(fassung_von, id), zustand FROM dokument WHERE id = ?", (dok,)).fetchone()
        aus.append(("beleg", c.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id IN (?, ?)", (dok, r[0])).fetchone() is not None, r[1] == "ignoriert"))
    return hashlib.sha256(repr(aus).encode()).hexdigest(), aus


def _gesendet(p, pid):
    """Jede Antwort, die mit einem Klick geht, einmal gedrückt: [(Aufschrift, Antwort, Werte)]. Gespeichert wird dabei nichts."""
    gesendet = []

    def merken(route):
        if route.request.method != "POST":
            return route.fallback()
        gesendet.append(json.loads(route.request.post_data))
        route.fulfill(status=422, json={"fehler": {"code": "regel", "text": "Nur ein Test."}})
    weg = re.compile(r".*/api/pruefliste/\d+$")
    p.route(weg, merken)
    aus, kn = [], p.locator("#pfall :is([data-antwort],[data-vorschlag]):visible:enabled")
    for i in range(kn.count()):
        ziel = kn.nth(i)
        if not ziel.is_visible() or ziel.evaluate("n => n.tagName === 'A'"):
            continue
        text, davor = " ".join(ziel.inner_text().split()), len(gesendet)
        if text.endswith("…") or ziel.get_attribute("data-antwort") in ("hochladen", "einzeln", "neu_lesen", "spaeter"):
            continue
        ziel.click()
        p.wait_for_timeout(60)
        p.locator("html:not([data-anfragen])").wait_for(state="attached")      # was der Klick sendet, ist angekommen und beantwortet
        if len(gesendet) > davor:
            aus.append((text, gesendet[-1]["antwort"], gesendet[-1].get("werte") or {}))
    p.unroute(weg)
    return aus


def _regel_4(pfad, pid, dok, gesendet):
    """Jede Antwort an einer eigenen Kopie des Bestands ausgeführt: Keine zwei hinterlassen denselben Stand."""
    da, aus = {}, []
    for text, antwort, werte in gesendet:
        kopie = Path(pfad).with_name("kopie.db")
        kopie.unlink(missing_ok=True)
        with contextlib.closing(sqlite3.connect(pfad)) as quelle, contextlib.closing(sqlite3.connect(kopie)) as ziel:
            quelle.backup(ziel)
        with contextlib.closing(db.oeffnen(kopie)) as c:
            try:
                antworten.antworten(c, pid, antwort, werte)
            except buchen.Fehler as f:
                aus.append(f"„{text}“ geht nicht: {f}")
                continue
            stand = _stand(c, dok)[0]
        # dieselbe Antwort zu zwei Zeilen des Auszugs: Der Knopf nennt die Zeile, und nur sie gilt danach als geprüft
        if stand in da and not (da[stand][1] == antwort and "bewegung" in werte):
            aus.append(f"„{da[stand][0]}“ und „{text}“ führen zum selben Ergebnis")
        da.setdefault(stand, (text, antwort))
    return aus


@pytest.mark.parametrize("teil", range(TEILE))
def test_vier_regeln_gelten_fuer_jede_frage(browser, muster, teil):  # noqa: F811
    s, maengel = Seite(browser, muster[0]), []
    try:
        for name, pid in F.je_fall(muster[1], list(F.FAELLE)[teil::TEILE]):
            p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
            p.locator("#pfall #einzelheiten").wait_for(state="attached")
            s.ruhig()
            for auf in ("#trotzdem-jetzt", "#pfall .andere-angaben"):
                if p.locator(auf).count():
                    s.aufklappen(auf)
            vorgewaehlt = p.evaluate(VORGEWAEHLT)             # vor der eigenen Wahl des Tests
            for wahl in p.locator("#pfall input[name=was-war-es]").all()[:1]:
                wahl.check()
            d = next(x for x in s.ersatz.echt("/api/pruefliste?status=offen")["pruefpunkte"] if x["id"] == pid)
            d["_text"], a = d["text"] or "", {**p.evaluate(SAMMELN), "vorgewaehlt": vorgewaehlt}
            maengel += [f"{name}: {m}" for m in (*_regel_1(d, a), *_regel_2(d, a, name), *_regel_3(d, a, _anders(muster[1], d)), *_worte(p), *_regel_4(muster[1], pid, d["dokument_id"], _gesendet(p, pid)))]
            p.goto("about:blank")
    finally:
        s.schliessen()
    assert maengel == [], "\n".join(["", *maengel])
