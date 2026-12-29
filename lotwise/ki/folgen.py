"""Was ein Schreibvorgang bewirkt hat, für jedes schreibende Werkzeug gleich: Buchungen, Fragen, Bestand, Vergleich mit der Bank und
der Rückweg. Im Probelauf wird dasselbe gelesen, bevor alles verworfen wird; Nummern neuer Einträge fehlen dann, denn es gibt sie
danach nicht."""
import json

from lotwise import db
from lotwise.einlesen import annahme, kontobuchungen, pruefliste
from lotwise.einlesen.antworten import WIEDER_OEFFENBAR
from lotwise.kern import buchen
from lotwise.ki import dauerhaft, formen as fo
from lotwise.ki.dauerhaft import OHNE_RUECKNAHME
from lotwise.ki.filter import D, G, K, N, T, Je

HOECHSTENS = 20
UNGEPRUEFT = "Danach laufen noch wartende Belege im Hintergrund. Was sie ändern, ist hier nicht geprüft und lässt sich vielleicht nicht zurücknehmen."
ZU_VIELE = ("Es warten zu viele Belege: Was dieser Schritt bei ihnen auslöst, ließ sich in der kurzen Zeit nicht prüfen. "
            "Es hilft, in Lotwise die offenen Fragen dazu zu klären oder die fehlenden Belege dort hochzuladen.")
KEIN_RUECKWEG, TEILS_OHNE = "Dafür gibt es keinen Rückweg.", "Ein Teil davon hat keinen Rückweg"
FORM = {"probe": K, "umfang": Je(K), "buchungen": [{**fo.BUCHUNG, "neu": K}], "kontobuchungen": [{**fo.KONTOBUCHUNG, "neu": K}], "fragen_neu": [{"id": K, "art": K, "text": D}], "fragen_wartend": K,
        "fragen_erledigt": [K], "bestand": [{"isin": K, "name": N, "vorher": G, "nachher": G}], "abweichungen_bank": {"vorher": K, "nachher": K},
        "belege_wartend": K, "hinweis": T, "zitate": [D], "endgueltig": K,
        "zuruecknehmen": [{"werkzeug": K, "hinweis": T, "eingaben": {**{k: K for k in ("buchung_id", "korrektur_id", "stapel_id", "papier", "datum",
                                                                                       "kurs", "waehrung", "kontobuchung_id", "wieder_in_kraft", "mit", "durchgesehen")},
                                                                    "frage_ids": [K], "papiere": [K]}}]}


def stand(con) -> dict:
    from lotwise.web.routen_papiere import _bestaende
    return {"offen": {i for (i,) in con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'")}, "bestand": _bestaende(con),
            "abweichungen": con.execute("SELECT count(*) FROM abgleich WHERE status = 'abweichung'").fetchone()[0],
            "korrektur": con.execute("SELECT coalesce(max(id), 0) FROM korrektur").fetchone()[0],
            "dauerhaft": dauerhaft.stand(con), "vorgemerkt": con.vorgemerkt}


def lesen(ruf, vorher) -> dict:
    con, danach, namen = ruf.con, stand(ruf.con), fo.namen(ruf.con)
    vorgang = ruf.vermerk.vorgang
    r = con.execute("SELECT umfang FROM ki_vorgang WHERE id = ?", (vorgang,)).fetchone()
    ziele = con.execute("SELECT art, ziel_id, neu FROM ki_ziel WHERE vorgang_id = ? ORDER BY ziel_id", (vorgang,)).fetchall()
    ziele = [z for z in ziele if not (z[2] and ruf.probe)] + [z for z in ziele if z[2] and ruf.probe]
    buchungen = []
    for _, i, neu in [z for z in ziele if z[0] == "buchung"][:HOECHSTENS]:
        b = buchen.als_api(con, i)
        buchungen.append({**b, "id": None if neu and ruf.probe else i, "neu": bool(neu), "name": namen.get(b["isin"])})
    zahlungen = [{**{k: z[k] for k in ("art", "datum", "betrag", "waehrung", "notiz", "aktiv")}, "bankkonto": z["konto_name"], "neu": bool(neu),
                  "id": None if neu and ruf.probe else i}
                 for i, neu in [z[1:] for z in ziele if z[0] == "kontobuchung"][:HOECHSTENS] for z in [kontobuchungen.als_api(con, i)]]
    neu, selbst = danach["offen"] - vorher["offen"], pruefliste.wartende_ids(con)       # was sich von selbst löst, zählt nicht als Frage
    fragen = [dict(con.execute("SELECT id, art, text FROM pruefpunkt WHERE id = ?", (i,)).fetchone())
              for i in sorted(neu - selbst)[:HOECHSTENS]]
    bestand = [{"isin": i, "name": namen.get(i), "vorher": round(vorher["bestand"].get(i, 0), 6), "nachher": round(danach["bestand"].get(i, 0), 6)}
               for i in sorted({*vorher["bestand"], *danach["bestand"]}) if abs(vorher["bestand"].get(i, 0) - danach["bestand"].get(i, 0)) > 1e-6]
    erledigt = sorted(vorher["offen"] - danach["offen"])
    return {"umfang": json.loads(r[0]) if r else {}, "buchungen": buchungen, "kontobuchungen": zahlungen,
            "fragen_neu": [{**f, "id": None if ruf.probe else f["id"]} for f in fragen], "fragen_wartend": len(neu & selbst), "fragen_erledigt": erledigt[:200],
            "bestand": bestand[:HOECHSTENS], "abweichungen_bank": {"vorher": vorher["abweichungen"], "nachher": danach["abweichungen"]},
            "belege_wartend": annahme.wartend(con) if db.einstellung(con, "wartende_bis", None) else 0,
            "zuruecknehmen": _rueckweg(con, ruf, vorher, ziele, erledigt),
            **({} if r else {"hinweis": "Es hat sich nichts geändert."})}


def mit(ruf, vorher, ergebnis, nachlauf=False) -> dict:
    """Ergebnis des Werkzeugs mit seinen Folgen; Hinweise beider Seiten bleiben. nachlauf: auch nachsehen, was wartende Belege danach täten
    (nur im Probelauf). `endgueltig` ist None, wenn das offen bleibt: im echten Lauf mit dem Recht oder wenn die Zeit nicht reicht."""
    aus = lesen(ruf, vorher)
    weg, anders = ergebnis.get("zuruecknehmen", aus["zuruecknehmen"]), ergebnis.get("rueckweg")
    ohne = _entschieden(ruf.con, aus) and not weg and not anders
    was = dauerhaft.bleibt(ruf.con, vorher["dauerhaft"], ruf.zugang.ohne_rueckweg)
    offen = None
    if not (ohne or was) and ruf.con.vorgemerkt != vorher["vorgemerkt"] and annahme.wartet(ruf.con):
        if nachlauf:
            was, fertig = dauerhaft.einmal_im_nachlauf(ruf, vorher["dauerhaft"], ruf.zugang.ohne_rueckweg)
            offen = None if was or fertig else ZU_VIELE
        elif ruf.zugang.ohne_rueckweg:           # ohne das Recht ist es schon vor dem Schreiben geprüft (rahmen._freigabe)
            offen = UNGEPRUEFT
    aus["endgueltig"] = None if offen else bool(ohne or was)
    if was:
        aus.pop("hinweis", None)                  # „nichts geändert“ meint die Buchungen
    hinweise = [h for h in (aus.get("hinweis"), KEIN_RUECKWEG if ohne else f"{TEILS_OHNE}: {'; '.join(was)}." if was else offen, anders, ergebnis.get("hinweis")) if h]
    return {**aus, **{k: v for k, v in ergebnis.items() if k != "rueckweg"}, **({"hinweis": " ".join(hinweise)} if hinweise else {})}


def _entschieden(con, aus):
    """Ob außer einem neuen Beleg und seinen Fragen etwas geschehen ist; Fragen, die sich dabei von selbst erledigen, zählen nicht."""
    rest = set(aus["umfang"]) - {"belege_neu", "fragen_offen", "fragen_wartend"}
    if rest == {"fragen_erledigt"}:
        return any(con.execute("SELECT 1 FROM pruefpunkt WHERE id = ? AND loesung <> 'von selbst'", (i,)).fetchone() for i in aus["fragen_erledigt"])
    return bool(rest)


def _rueckweg(con, ruf, vorher, ziele, erledigt):
    """Aufrufe, die das Ergebnis zurücknehmen. Im Probelauf nur die Werkzeuge, denn die Nummern gibt es noch nicht."""
    schritte = [("import_zuruecknehmen", {"stapel_id": i}) for art, i, neu in ziele if art == "stapel" and neu and ruf.zugang.ohne_rueckweg]
    if not schritte:
        schritte = [("buchung_ausser_kraft", {"buchung_id": i}) for art, i, neu in ziele if art == "buchung" and neu]
        schritte += [("kontobuchung_ausser_kraft", {"kontobuchung_id": i}) for art, i, neu in ziele if art == "kontobuchung" and neu]
    for i, aktiv in [(i, con.execute("SELECT aktiv FROM kontobuchung WHERE id = ?", (i,)).fetchone()[0])
                     for art, i, neu in ziele if art == "kontobuchung" and not neu]:
        schritte.append(("kontobuchung_ausser_kraft", {"kontobuchung_id": i, **({} if aktiv else {"wieder_in_kraft": True})}))
    neue = {i for art, i, neu in ziele if neu and art == "buchung"}
    for i, b in con.execute(f"""SELECT id, buchung_id FROM korrektur WHERE id > ? AND zu_korrektur IS NULL AND
                                feld NOT IN ({','.join('?' * len(OHNE_RUECKNAHME))}) ORDER BY id DESC""", (vorher["korrektur"], *OHNE_RUECKNAHME)):
        if b not in neue:
            schritte.append(("korrektur_zuruecknehmen", {"korrektur_id": i}))
    alt = vorher["dauerhaft"]["handkurse"]
    gedeckt = dauerhaft.kurse_mit_rueckweg(con, vorher["dauerhaft"])
    for (p, tag), wert in dauerhaft.handkurse(con).items():
        if (p, tag) in alt and alt[p, tag] != wert and (p, tag, "hand") not in gedeckt:
            isin = con.execute("SELECT isin FROM papier WHERE id = ?", (p,)).fetchone()[0]
            schritte.append(("kurs_von_hand", {"papier": isin, "datum": tag, "kurs": alt[p, tag][0], "waehrung": alt[p, tag][1]}))
    # ein von selbst gebuchter Split geht über seine Buchung zurück (buchung_ausser_kraft, oben), das öffnet die Frage mit
    wieder = [i for i in erledigt if con.execute(f"SELECT 1 FROM pruefpunkt WHERE id = ? AND loesung <> 'selbst_gebucht' AND loesung IN ({','.join('?' * len(WIEDER_OEFFENBAR))})",
                                                 (i, *WIEDER_OEFFENBAR)).fetchone()]
    if not ruf.zugang.ohne_rueckweg:             # eine ignorierte Nummer öffnet nur ein Schlüssel mit dem Recht
        wieder = [i for i in wieder if not con.execute("SELECT 1 FROM pruefpunkt WHERE id = ? AND unterart IN ('neues_depot', 'neues_konto')", (i,)).fetchone()]
    if wieder:
        schritte.append(("frage_wieder_oeffnen", {"frage_ids": wieder[:200]}))
    if ruf.probe:
        return [{"werkzeug": w} for w in dict.fromkeys(w for w, _ in schritte)]
    aus = [{"werkzeug": w, "eingaben": e} for w, e in schritte[:HOECHSTENS]]
    if len(schritte) > HOECHSTENS:
        aus.append({"hinweis": f"und {len(schritte) - HOECHSTENS} weitere; ihre Nummern stehen in buchungen und buchung"})
    return aus
