// Ein Paket einer Sammelaufgabe senden, für alle Sammelfenster gleich: bis zu drei Versuche. Bleibt die Antwort aus (Abbruch am Proxy,
// Verbindung weg), zuerst nachsehen, was der Server schon erledigt hat, dann mit dem Rest weiter.
//   senden(teil)     schickt das Paket und wertet die Antwort aus
//   offene()         Kennungen, die der Server noch offen hat; id(z): Kennung einer Zeile
//   erledigt(z)      der Server hat z erledigt, nur seine Antwort fehlte
//   nochmal(versuch) vor jedem weiteren Versuch; angehalten(): dann keinen weiteren
// Zurück: null (gesendet), { fehler } (abgelehnt, mit Grund) oder { stumm: true } (dreimal keine Antwort)
export async function paketSenden(teil, { senden, offene, id, erledigt, nochmal, angehalten = () => false }) {
  for (let versuch = 1; teil.length; versuch++) {
    try { await senden(teil); return null; }
    catch (e) {
      if (!e.unklar && e.status !== 0) return { fehler: e };
      try {
        const offen = await offene();
        teil.filter(z => !offen.has(id(z))).forEach(erledigt);
        teil = teil.filter(z => offen.has(id(z)));
      } catch (e2) { /* auch das Nachsehen ging nicht: noch einmal versuchen */ }
      if (!teil.length) return null;
      if (versuch >= 3 || angehalten()) return { stumm: true };
      nochmal(versuch + 1);
      await new Promise(r => setTimeout(r, versuch * 2000));
    }
  }
  return null;
}
