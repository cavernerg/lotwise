"""ZIP aller Belege: als Datenstrom, die PDFs gehen in Stücken durch, nie alle zugleich im Speicher.

Namen: <Belegdatum>_<Art>_<ISIN>_<Nummer>.pdf, zum Beispiel 2024-03-12_abrechnung_ZZ00NORD0002_7.pdf. Mehrere Papiere ergeben
`mehrere-papiere`, keines `ohne-papier`, ohne Datum `ohne-datum`; weitere Fassungen tragen `-fassung` hinter der Nummer. Die Nummer macht
jeden Namen eindeutig. Dateinamen der Nutzer stehen nicht darin. PDFs werden ungepackt abgelegt (sie sind schon komprimiert).
Fehlt eine Datei oder liegt ihr Pfad außerhalb des Belegordners, wird sie übersprungen und am Ende in FEHLT.txt genannt.
Viele Belege ergeben mehrere ZIPs (`teile`), jedes so klein, dass es sich wieder einspielen lässt (datei_gesamt.MAX_BYTES)."""
import re
import zipfile
from pathlib import Path

STUECK = 64 * 1024
TEIL_BYTES = 45 * 2**20      # PDFs und Verzeichnis eines Teils; mit Abstand unter der Grenze für Uploads (50 MiB)
TEIL_DATEIEN = 1_900         # unter datei_gemeinsam.MAX_ZIP_DATEIEN


class _Puffer:
    """Schreibziel ohne seek/tell: ZipFile schreibt dann Datenbeschreibungen hinter jede Datei."""

    def __init__(self):
        self.teile = bytearray()

    def write(self, b):
        self.teile += b
        return len(b)

    def flush(self):
        pass

    def leeren(self) -> bytes:
        aus, self.teile = bytes(self.teile), bytearray()
        return aus


def _slug(text, standard):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text or "").strip("-.") or standard


def eintraege(con) -> list[tuple[str, str]]:
    """[(Name im ZIP, Pfad unter dem Belegordner)] nach Nummer."""
    papiere = {}
    for dok, isin in con.execute("""SELECT DISTINCT b.dokument_id, p.isin FROM beleg_bezug b JOIN buchung u ON u.id = b.buchung_id
                                    JOIN papier p ON p.id = u.papier_id"""):
        papiere.setdefault(dok, set()).add(isin)
    aus = []
    for r in con.execute("SELECT id, belegart, belegdatum, fassung_von, pfad FROM dokument ORDER BY id"):
        isins = papiere.get(r["fassung_von"] or r["id"], set())
        papier = "ohne-papier" if not isins else "mehrere-papiere" if len(isins) > 1 else _slug(next(iter(isins)), "papier")
        nr = f"{r['id']}-fassung" if r["fassung_von"] else str(r["id"])
        aus.append((f"{_slug(r['belegdatum'], 'ohne-datum')}_{_slug(r['belegart'], 'beleg')}_{papier}_{nr}.pdf", r["pfad"]))
    return aus


def teile(con, ordner) -> list[list[tuple[str, str]]]:
    """eintraege, in Teile von höchstens TEIL_BYTES und TEIL_DATEIEN geschnitten; mindestens ein Teil (auch ohne Belege)."""
    wurzel, aus, summe = Path(ordner).resolve(), [[]], 0
    for name, pfad in eintraege(con):
        datei = wurzel / pfad
        n = (datei.stat().st_size if datei.is_file() else 0) + 4 * len(name) + 300   # Name in zwei Verzeichnissen und in FEHLT.txt
        if aus[-1] and (summe + n > TEIL_BYTES or len(aus[-1]) >= TEIL_DATEIEN):
            aus.append([])
            summe = 0
        aus[-1].append((name, pfad))
        summe += n
    return aus


def strom(con, ordner, teil=1):
    """Ein Teil (ab 1) als Folge von Bytes. Liest die Liste sofort, danach nur noch Dateien."""
    liste, wurzel, puffer, fehlt = teile(con, ordner)[teil - 1], Path(ordner).resolve(), _Puffer(), []
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_STORED) as z:
        for name, pfad in liste:
            datei = (wurzel / pfad).resolve()
            if not datei.is_relative_to(wurzel) or not datei.is_file():
                fehlt.append(name)
                continue
            info = zipfile.ZipInfo.from_file(datei, name)
            info.compress_type = zipfile.ZIP_STORED
            with datei.open("rb") as quelle, z.open(info, "w") as ziel:
                while stueck := quelle.read(STUECK):
                    ziel.write(stueck)
                    if puffer.teile:
                        yield puffer.leeren()
            yield puffer.leeren()
        if fehlt:
            z.writestr("FEHLT.txt", "Diese Belege fehlen im Belegordner:\n" + "\n".join(fehlt) + "\n")
    yield puffer.leeren()
