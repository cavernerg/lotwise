"""Bestätigung der Bedingungen einer Quelle durch einen Verwalter (konten.sqlite, Tabelle zustimmung). Sie gilt nur für die Fassung,
die bestätigt wurde; ohne gültige Bestätigung geht keine Anfrage hinaus. Wird das bestätigende Konto gelöscht, ist sie weg."""


def gueltig(konten, quelle) -> dict | None:
    """{"fassung", "zeit", "konto"} oder None."""
    if konten is None:
        return None
    with konten._con() as con:
        r = con.execute("""SELECT z.fassung, z.zeit, k.name FROM zustimmung z LEFT JOIN konto k ON k.id = z.konto_id
                           WHERE z.quelle = ? AND z.fassung = ?""", (quelle.KENNUNG, quelle.BEDINGUNGEN.fassung)).fetchone()
    return {"fassung": r[0], "zeit": r[1], "konto": r[2]} if r else None


def setzen(konten, quelle, konto_id, zeit):
    with konten.transaktion() as con:
        con.execute("INSERT OR REPLACE INTO zustimmung(quelle, fassung, konto_id, zeit) VALUES (?, ?, ?, ?)",
                    (quelle.KENNUNG, quelle.BEDINGUNGEN.fassung, konto_id, zeit))


def zuruecknehmen(konten, quelle):
    with konten.transaktion() as con:
        con.execute("DELETE FROM zustimmung WHERE quelle = ?", (quelle.KENNUNG,))
