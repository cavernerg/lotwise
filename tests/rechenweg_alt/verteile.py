"""Eingefrorene Fassung von lotwise.kern.ableitung.verteile vor dem Rechenweg mit ganzen Zahlen (nur Referenz im Test)."""
from fractions import Fraction


def verteile(betrag_ct, gewichte) -> list[int]:
    """Betrag exakt nach Gewichten aufteilen: Restcent an die größten Nachkommareste, bei Gleichstand an den
    kleineren Index (Aufrufer reichen Tranchen nach ID sortiert). Vorzeichen bleibt; Summe immer exakt."""
    s = sum(gewichte)
    if s == 0:
        if betrag_ct:
            raise ValueError("Betrag ohne Gewichte")
        return [0] * len(gewichte)
    b = abs(betrag_ct)
    q = [Fraction(b * g, s) for g in gewichte]
    teile = [int(x) for x in q]
    for i in sorted(range(len(q)), key=lambda i: (teile[i] - q[i], i))[:b - sum(teile)]:
        teile[i] += 1
    return [-t for t in teile] if betrag_ct < 0 else teile
